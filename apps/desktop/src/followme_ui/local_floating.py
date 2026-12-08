"""Compact 3-button corner micro-dock & expandable command companion sharing TaskSetupWindow's real authority."""
from PySide6.QtCore import (
    QEasingCurve, QParallelAnimationGroup, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .design_system import (
    BrandGlyph, apply_widget_style, build_dock_stylesheet, icon as ds_icon,
    tokens,
)
from .qt_input import ImeSafeLineEdit

DOCK_STYLE = build_dock_stylesheet("light")

EDGE_MARGIN = 18
IDLE_OPACITY = 0.85


class _SoftPopupBase(QWidget):
    """Frameless translucent mini-popover anchored gracefully above/beside the corner dock."""

    def __init__(self, dock, object_name):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._dock = dock
        self._theme = dock._theme
        self._show_anim = None
        self.setObjectName(object_name)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)

    def _paint_card_shadow(self, surface, radius=15.0):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        r, g, b = tokens(self._theme)["shadow"]
        card = QRectF(surface.geometry())
        for spread, alpha in ((6, 4), (4, 8), (2, 12)):
            painter.setBrush(QColor(r, g, b, alpha))
            painter.drawRoundedRect(
                card.adjusted(-spread, -spread + 2, spread, spread + 2),
                radius + spread * 0.4,
                radius + spread * 0.4,
            )
        painter.end()

    def anchor_to_dock(self):
        self.adjustSize()
        dock_geo = self._dock.frameGeometry()
        screen = self._dock.screen()
        area = screen.availableGeometry() if screen is not None else dock_geo
        w, h = self.width(), self.height()
        # Prefer right-aligned above the corner pill; flip below if near top edge
        x = dock_geo.right() - w + 4
        x = max(area.left() + 10, min(x, area.right() - w - 10))
        y = dock_geo.top() - h - 6
        if y < area.top() + 10:
            y = dock_geo.bottom() + 6
        y = max(area.top() + 10, min(y, area.bottom() - h - 10))
        self.move(x, y)

    def stop_animation(self):
        if self._show_anim is not None:
            try:
                self._show_anim.stop()
                self._show_anim.deleteLater()
            except RuntimeError:
                pass
            self._show_anim = None

    def animate_show(self):
        """Apple-like subtle upward rise + opacity fade-in above the corner pill."""
        self.stop_animation()
        end_pos = self.pos()
        start_pos = QPoint(end_pos.x(), end_pos.y() + 10)
        self.setWindowOpacity(0.0)
        self.move(start_pos)
        self.show()
        self.raise_()
        group = QParallelAnimationGroup(self)
        p_anim = QPropertyAnimation(self, b"pos", group)
        p_anim.setDuration(190)
        p_anim.setStartValue(start_pos)
        p_anim.setEndValue(end_pos)
        p_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        o_anim = QPropertyAnimation(self, b"windowOpacity", group)
        o_anim.setDuration(175)
        o_anim.setStartValue(0.0)
        o_anim.setEndValue(1.0)
        o_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(p_anim)
        group.addAnimation(o_anim)
        self._show_anim = group
        group.start()


class WhisperHintBubble(_SoftPopupBase):
    """Lightweight non-intrusive 1-2 line reminder bubble triggered by 「提示」 or auto-guardian."""

    guide_requested = Signal()
    dismissed = Signal(str)
    mute_window_requested = Signal(int)

    def __init__(self, dock):
        super().__init__(dock, "WhisperPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedWidth(322)
        self._popup_key = ""
        self._popup_hwnd = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 8)
        outer.setSpacing(0)

        self.surface = QFrame()
        self.surface.setObjectName("WhisperSurface")
        outer.addWidget(self.surface)

        box = QVBoxLayout(self.surface)
        box.setContentsMargins(14, 11, 12, 10)
        box.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.title_label = QLabel("轻量提示")
        self.title_label.setObjectName("WhisperTitle")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(self.title_label, 1)
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("DockIconBtn")
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self._on_dismiss)
        head.addWidget(self.close_btn)
        box.addLayout(head)

        self.body_label = QLabel("")
        self.body_label.setObjectName("WhisperText")
        self.body_label.setTextFormat(Qt.TextFormat.PlainText)
        self.body_label.setWordWrap(True)
        box.addWidget(self.body_label)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(6)
        self.guide_link = QPushButton("标出位置 →")
        self.guide_link.setProperty("role", "link")
        self.guide_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.guide_link.clicked.connect(self._on_guide)
        footer.addWidget(self.guide_link)
        footer.addStretch(1)
        self.mute_btn = QPushButton("此窗免打扰")
        self.mute_btn.setObjectName("DockIconBtn")
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.clicked.connect(self._on_mute_window)
        self.mute_btn.setVisible(False)
        footer.addWidget(self.mute_btn)
        self.dismiss_btn = QPushButton("知道了")
        self.dismiss_btn.setObjectName("DockIconBtn")
        self.dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss_btn.clicked.connect(self._on_dismiss)
        footer.addWidget(self.dismiss_btn)
        box.addLayout(footer)

        self._auto_hide = QTimer(self)
        self._auto_hide.setSingleShot(True)
        self._auto_hide.setInterval(7000)
        self._auto_hide.timeout.connect(self.hide)
        self.apply_theme(dock._theme)

    def _on_dismiss(self):
        key = self._popup_key
        self._popup_key = ""
        self._popup_hwnd = 0
        self.hide()
        if key:
            self.dismissed.emit(key)

    def _on_mute_window(self):
        hwnd = int(self._popup_hwnd or 0)
        key = self._popup_key
        self._popup_key = ""
        self._popup_hwnd = 0
        self.hide()
        if key:
            self.dismissed.emit(key)
        if hwnd:
            self.mute_window_requested.emit(hwnd)

    def _on_guide(self):
        self._popup_key = ""
        self._popup_hwnd = 0
        self.hide()
        self.guide_requested.emit()

    def apply_theme(self, theme="light"):
        self._theme = "dark" if theme == "dark" else "light"
        self.setStyleSheet(build_dock_stylesheet(self._theme))
        self.update()

    def show_hint(self, title, body, *, can_guide=False, popup_key="", popup_hwnd=0, duration_ms=7000):
        self._popup_key = str(popup_key or "")
        self._popup_hwnd = int(popup_hwnd or 0)
        is_idle = self._popup_key.startswith("idle:")
        self.title_label.setText(title or "轻量提示")
        self.body_label.setText(body or "")
        self.guide_link.setVisible(bool(can_guide))
        self.mute_btn.setVisible(is_idle and self._popup_hwnd > 0)
        self.dismiss_btn.setText("先不用" if is_idle else "知道了")
        self.anchor_to_dock()
        self.animate_show()
        self._auto_hide.start(int(duration_ms))

    def enterEvent(self, event):
        self._auto_hide.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.isVisible():
            self._auto_hide.start(3500)
        super().leaveEvent(event)

    def paintEvent(self, event):
        self._paint_card_shadow(self.surface, radius=14.0)


class ClarifyMiniPopover(_SoftPopupBase):
    """Compact mini inquiry popover shown ONLY when 「引导」 cannot identify a target."""

    action_chosen = Signal(str, str)

    def __init__(self, dock):
        super().__init__(dock, "ClarifyPopup")
        self.setFixedWidth(326)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 8)
        outer.setSpacing(0)

        self.surface = QFrame()
        self.surface.setObjectName("ClarifySurface")
        outer.addWidget(self.surface)

        box = QVBoxLayout(self.surface)
        box.setContentsMargins(14, 12, 12, 12)
        box.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self._glyph = BrandGlyph(18, dock._theme)
        head.addWidget(self._glyph)
        self.title_label = QLabel("需要确认一下下一步")
        self.title_label.setObjectName("E18CardTitle")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(self.title_label, 1)
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("DockIconBtn")
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.hide)
        head.addWidget(self.close_btn)
        box.addLayout(head)

        self.reason_label = QLabel("")
        self.reason_label.setObjectName("E18Muted")
        self.reason_label.setTextFormat(Qt.TextFormat.PlainText)
        self.reason_label.setWordWrap(True)
        box.addWidget(self.reason_label)

        self.chips_row = QHBoxLayout()
        self.chips_row.setContentsMargins(0, 0, 0, 0)
        self.chips_row.setSpacing(6)
        self._chip_buttons = []
        box.addLayout(self.chips_row)

        self.vision_row = QHBoxLayout()
        self.vision_row.setContentsMargins(0, 0, 0, 0)
        self.vision_row.setSpacing(6)
        self.vision_scan_btn = QPushButton("单次视觉扫描定位")
        self.vision_scan_btn.setObjectName("ClarifyVisionScanBtn")
        self.vision_scan_btn.setProperty("role", "soft")
        self.vision_scan_btn.setProperty("icon_name", "crosshair")
        self.vision_scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vision_scan_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.vision_scan_btn.setToolTip("仅本次截取当前窗口单帧并定位按钮位置（需显式确认，不后台录屏）")
        self.vision_scan_btn.clicked.connect(lambda _=False: self._pick("vision_scan_l2"))
        self.vision_row.addWidget(self.vision_scan_btn)
        box.addLayout(self.vision_row)

        composer = QFrame()
        composer.setObjectName("ClarifyComposer")
        c_row = QHBoxLayout(composer)
        c_row.setContentsMargins(10, 3, 4, 3)
        c_row.setSpacing(5)
        self.input = ImeSafeLineEdit()
        self.input.setPlaceholderText("告诉我你现在想做什么…")
        self.input.setAccessibleName("向 FollowMe 说明下一步")
        self.input.returnPressed.connect(self._submit)
        c_row.addWidget(self.input, 1)
        self.send_btn = QPushButton("↑")
        self.send_btn.setObjectName("DockSend")
        self.send_btn.setProperty("role", "primary")
        self.send_btn.setFixedSize(26, 26)
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.clicked.connect(self._submit)
        c_row.addWidget(self.send_btn)
        box.addWidget(composer)

        self.apply_theme(dock._theme)

    def apply_theme(self, theme="light"):
        self._theme = "dark" if theme == "dark" else "light"
        self.setStyleSheet(build_dock_stylesheet(self._theme))
        self._glyph.set_theme(self._theme)
        if hasattr(self, "vision_scan_btn"):
            t = tokens(self._theme)
            self.vision_scan_btn.setIcon(ds_icon("crosshair", t["ink_secondary"], 14))
            self.vision_scan_btn.setIconSize(QSize(14, 14))
        self.update()

    def present(self, reason, *, reason_kind="no_target", fg_window=None, suggestions=None):
        self.reason_label.setText(reason or "暂未识别到具体位置，请告诉我你想做什么？")
        while self.chips_row.count():
            item = self.chips_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._chip_buttons = []
        app_lbl = (fg_window or {}).get("category_label") if isinstance(fg_window, dict) else None
        if isinstance(suggestions, (list, tuple)) and suggestions:
            options = list(suggestions)[:3]
        elif reason_kind == "no_target":
            options = [("重新读取表格", "read"), ("分析获取建议", "analyze"), ("引导其他软件", "universal")]
        elif reason_kind == "fg_window" and app_lbl:
            options = [(f"在{app_lbl}里找入口", "universal"), ("新建表格核对", "new_task")]
        else:
            options = [("新建表格核对", "new_task"), ("引导当前桌面软件", "universal")]
        if app_lbl:
            self.input.setPlaceholderText(f"在「{app_lbl}」里想做什么？回车立即标出位置…")
        else:
            self.input.setPlaceholderText("告诉我你现在想做什么…")
        for label, key in options:
            btn = QPushButton(label)
            btn.setProperty("role", "example")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._pick(k))
            self._chip_buttons.append(btn)
            self.chips_row.addWidget(btn)
        self.chips_row.addStretch(1)
        self.input.clear()
        self.anchor_to_dock()
        self.animate_show()
        self.activateWindow()
        self.input.setFocus()

    def _pick(self, key):
        self.hide()
        self.action_chosen.emit(key, self.input.text().strip())

    def _submit(self):
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.hide()
        self.action_chosen.emit("submit_text", text)

    def paintEvent(self, event):
        self._paint_card_shadow(self.surface, radius=15.0)


class _DragHeader(QFrame):
    """Frameless drag handle for moving the expanded floating companion smoothly."""

    def __init__(self, panel):
        super().__init__()
        self._panel = panel
        self._drag_offset = None
        self.setObjectName("DockHeader")
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self._panel.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            target = event.globalPosition().toPoint() - self._drag_offset
            screen = self._panel.screen()
            if screen is not None:
                area = screen.availableGeometry()
                x = max(area.left() - self._panel.width() + 80, min(target.x(), area.right() - 80))
                y = max(area.top(), min(target.y(), area.bottom() - 48))
                target = QPoint(x, y)
            self._panel.move(target)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class _DraggablePillIcon(QPushButton):
    """Brand icon button on the 3-button corner pill: click expands, drag moves & snaps."""

    def __init__(self, panel, theme="light"):
        super().__init__()
        self._panel = panel
        self._press_global = None
        self._drag_offset = None
        self._dragging = False
        self.setObjectName("PillIconBtn")
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击展开迷你控制面板 · 拖动可移到任意角落")
        self.setAccessibleName("展开 FollowMe 悬浮面板")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(0)
        self.glyph = BrandGlyph(28, theme)
        self.glyph.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.glyph)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self._panel.frameGeometry().topLeft()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_global is not None and event.buttons() & Qt.MouseButton.LeftButton:
            cur = event.globalPosition().toPoint()
            if not self._dragging and (cur - self._press_global).manhattanLength() >= 6:
                self._dragging = True
                self._panel.hide_popovers()
            if self._dragging and self._drag_offset is not None:
                target = cur - self._drag_offset
                screen = self._panel.screen()
                if screen is not None:
                    area = screen.availableGeometry()
                    x = max(area.left() + 6, min(target.x(), area.right() - self._panel.width() - 6))
                    y = max(area.top() + 6, min(target.y(), area.bottom() - self._panel.height() - 6))
                    target = QPoint(x, y)
                self._panel.move(target)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        was_dragging = self._dragging
        self._press_global = None
        self._drag_offset = None
        self._dragging = False
        if was_dragging:
            self.setDown(False)
            self._panel.snap_to_nearest_edge()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class TelemetryMiniBar(QLabel):
    """Compact single-line telemetry summary inside the expanded corner drawer."""

    def __init__(self, parent=None):
        super().__init__("脱敏 0 项 · 省 0% Token · L1 —", parent)
        self.setObjectName("TelemetryMiniBar")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def update_telemetry(self, snapshot):
        data = snapshot if isinstance(snapshot, dict) else {}
        mc = data.get("masking_counts") or {}
        masked = int(mc.get("total", 0) or 0)
        pct = float(data.get("token_savings_pct", 0.0) or 0.0)
        l1_ms = float(data.get("l1_avg_latency_ms", 0.0) or 0.0)
        l1_str = f"{l1_ms:.0f}ms" if l1_ms > 0 else "—"
        self.setText(f"脱敏 {masked} 项 · 省 {pct:.0f}% Token · L1 {l1_str}")


class LocalTaskFloatingPanel(QWidget):
    """Dual-form floating companion:
    - Compact (`_folded=True`): ultra-small 3-button corner micro-dock `[Icon] · 提示 · 引导`
      with quiet idle translucency, magnetic edge-snap, Whisper Hint bubble, and Clarification Mini-Popover.
    - Expanded (`_folded=False`): sleek command drawer anchored at the same corner for full work control.
    """

    chain_create_requested = Signal()
    chain_advance_requested = Signal()
    chain_skip_requested = Signal()
    chain_reset_requested = Signal()
    habit_dismiss_requested = Signal(str)

    def __init__(self, owner):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.owner = owner
        self.disposed = False
        self._folded = False
        self._messages = ()
        self._theme = getattr(owner, "_ui_theme", "light")
        self._hovered = False
        self._snap_anim = None
        self._opacity_anim = None
        self._fold_anim = None
        self._fold_effect_target = None
        self._enter_anim = None
        self._active_habit_id = ""
        self.buttons = {}
        self.setObjectName("TaskDock")
        self.setWindowTitle("FollowMe · 角落伴侣")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._expanded_size = QSize(344, min(588, self.screen().availableGeometry().height() - 84))
        self.setMinimumSize(320, 420)
        self.resize(self._expanded_size)

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(6, 6, 6, 8)
        self._outer.setSpacing(0)

        # ---- 1. Compact 3-Button Corner Micro-Dock (`[图标] · 提示 · 引导`) ----
        self.corner_pill = QFrame()
        self.corner_pill.setObjectName("CornerPillSurface")
        pill_row = QHBoxLayout(self.corner_pill)
        pill_row.setContentsMargins(6, 5, 6, 5)
        pill_row.setSpacing(4)

        self.pill_icon_btn = _DraggablePillIcon(self, self._theme)
        self.pill_icon_btn.clicked.connect(lambda: self.set_folded(False))
        pill_row.addWidget(self.pill_icon_btn)

        self.pill_hint_btn = QPushButton("提示")
        self.pill_hint_btn.setObjectName("PillHintBtn")
        self.pill_hint_btn.setFixedHeight(32)
        self.pill_hint_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill_hint_btn.setToolTip("轻量提醒一下（不画屏打扰）")
        self.pill_hint_btn.clicked.connect(self._on_corner_hint)
        pill_row.addWidget(self.pill_hint_btn)

        self.pill_guide_btn = QPushButton("引导")
        self.pill_guide_btn.setObjectName("PillGuideBtn")
        self.pill_guide_btn.setFixedHeight(32)
        self.pill_guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill_guide_btn.setToolTip("直接在屏幕上指出下一步位置；无法识别时弹出迷你询问小窗")
        self.pill_guide_btn.clicked.connect(self._on_corner_guide)
        pill_row.addWidget(self.pill_guide_btn)

        self.corner_pill.setVisible(False)
        self._outer.addWidget(self.corner_pill)

        # ---- 2. Expanded Command Drawer Surface ----
        self.surface = QFrame()
        self.surface.setObjectName("DockSurface")
        self._outer.addWidget(self.surface, 1)

        surface_layout = QVBoxLayout(self.surface)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.setSpacing(0)

        self._header = _DragHeader(self)
        header = QHBoxLayout(self._header)
        header.setContentsMargins(12, 8, 8, 8)
        header.setSpacing(7)

        self._glyph = BrandGlyph(22, self._theme)
        header.addWidget(self._glyph)
        self.brand = self._label("FollowMe", name="E18BrandName")
        self.brand.setWordWrap(False)
        header.addWidget(self.brand)
        self.guardian_pill = QPushButton("守护:关")
        self.guardian_pill.setObjectName("DockIconBtn")
        self.guardian_pill.setFixedHeight(22)
        self.guardian_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.guardian_pill.setToolTip("一键开启/关闭全桌面实时守护（自动检测报错与长时间无操作）")
        self.guardian_pill.clicked.connect(owner.toggle_guardian)
        header.addWidget(self.guardian_pill)
        header.addStretch(1)

        self.open_main = QPushButton("↗")
        self.open_main.setObjectName("DockIconBtn")
        self.open_main.setFixedHeight(24)
        self.open_main.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_main.setAccessibleName("展开主界面")
        self.open_main.setToolTip("展开主界面")
        self.open_main.clicked.connect(self._show_main)
        header.addWidget(self.open_main)

        self.fold_button = QPushButton("收起")
        self.fold_button.setObjectName("DockIconBtn")
        self.fold_button.setFixedHeight(24)
        self.fold_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fold_button.setToolTip("收起为右下角 3 键迷你胶囊；不改变任务与授权状态")
        self.fold_button.clicked.connect(self.toggle_fold)
        header.addWidget(self.fold_button)

        self.hide_button = QPushButton("×")
        self.hide_button.setObjectName("DockIconBtn")
        self.hide_button.setFixedSize(24, 24)
        self.hide_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide_button.setAccessibleName("隐藏悬浮窗")
        self.hide_button.setToolTip("隐藏悬浮窗")
        self.hide_button.clicked.connect(self.close)
        header.addWidget(self.hide_button)
        surface_layout.addWidget(self._header)

        self.expanded = QWidget()
        expanded = QVBoxLayout(self.expanded)
        expanded.setContentsMargins(12, 10, 12, 10)
        expanded.setSpacing(8)
        surface_layout.addWidget(self.expanded, 1)

        self.task_label = self._label("尚未确认任务")
        self.task_label.setObjectName("DockTask")
        expanded.addWidget(self.task_label)

        meta_box = QVBoxLayout()
        meta_box.setContentsMargins(0, 0, 0, 0)
        meta_box.setSpacing(2)
        self.screen_label = self._label("画面：未采集")
        self.screen_label.setObjectName("E18Muted")
        meta_box.addWidget(self.screen_label)
        self.permission_label = self._label("")
        self.permission_label.setObjectName("E18Muted")
        meta_box.addWidget(self.permission_label)
        self.telemetry_bar = TelemetryMiniBar()
        self.telemetry_bar.setObjectName("E18Muted")
        meta_box.addWidget(self.telemetry_bar)
        expanded.addLayout(meta_box)

        # Compact Safety Strip
        self.safety_widget = QFrame()
        self.safety_widget.setObjectName("DockSafetyBar")
        safety = QHBoxLayout(self.safety_widget)
        safety.setContentsMargins(4, 4, 4, 4)
        safety.setSpacing(5)
        for key, title, role in (("pause", "暂停", "ghost"), ("resume", "恢复", "soft"), ("revoke", "撤销", "danger")):
            btn = self._button(key, title, role=role)
            btn.setMinimumHeight(26)
            safety.addWidget(btn, 1)
        expanded.addWidget(self.safety_widget)

        # Primary Action Pair: 提示 & 引导
        self.excel_actions_widget = QWidget()
        actions = QHBoxLayout(self.excel_actions_widget)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(7)
        hint_btn = self._button("hint", "提示下一步", role="soft")
        guide_btn = self._button("guide_now", "指导下一步", role="accent")
        guide_btn.setProperty("icon_name", "crosshair")
        actions.addWidget(hint_btn, 1)
        actions.addWidget(guide_btn, 1)
        expanded.addWidget(self.excel_actions_widget)

        end_guide = self._button("end_guidance", "结束指导", role="ghost")
        expanded.addWidget(end_guide)

        # Scrollable live context & Q&A area
        self.body = QScrollArea()
        self.body.setWidgetResizable(True)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setMinimumHeight(0)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        content_widget = QWidget()
        content_widget.setObjectName("DockContent")
        content = QVBoxLayout(content_widget)
        content.setContentsMargins(0, 0, 2, 0)
        content.setSpacing(7)

        self.excel_tools_widget = QWidget()
        grid = QGridLayout(self.excel_tools_widget)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.addWidget(self._button("read", "读取已授权范围", role="ghost"), 0, 0)
        grid.addWidget(self._button("analyze", "分析表格，获取建议", role="soft"), 0, 1)
        content.addWidget(self.excel_tools_widget)

        for key, title in (("guide", "定位所选单元格"), ("hide_guide", "停止视觉指引"),
                           ("next_step", "指导下一步")):
            legacy = self._button(key, title, role="ghost")
            legacy.setVisible(False)
            content.addWidget(legacy)
        accept = self._button("accept_step", "接受本步", role="primary", accept=True)
        accept.setVisible(False)
        content.addWidget(accept)

        self.understanding_label = self._label("")
        self.evidence_label = self._label("")
        self.usage_label = self._label("")
        content.addWidget(self.understanding_label)
        content.addWidget(self.evidence_label)
        self.usage_label.hide()

        self.status_label = self._label("")
        self.status_label.setObjectName("E18Muted")
        content.addWidget(self.status_label)

        self.advice_label = self._label("")
        self.advice_label.setProperty("message", "assistant")
        content.addWidget(self.advice_label)

        self.invitation_label = self._label("")
        content.addWidget(self.invitation_label)

        # Compact Habit Recall Banner (hidden when no recalled non-PII habit)
        self.habit_banner = QFrame()
        self.habit_banner.setObjectName("HabitBanner")
        self.habit_banner.setProperty("card", True)
        habit_lay = QHBoxLayout(self.habit_banner)
        habit_lay.setContentsMargins(10, 7, 8, 7)
        habit_lay.setSpacing(6)
        self.habit_label = self._label("", name="E18Muted")
        habit_lay.addWidget(self.habit_label, 1)
        self.habit_dismiss_btn = QPushButton("忽略习惯")
        self.habit_dismiss_btn.setProperty("role", "ghost")
        self.habit_dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.habit_dismiss_btn.clicked.connect(self._on_habit_dismiss)
        habit_lay.addWidget(self.habit_dismiss_btn)
        self.habit_banner.setVisible(False)
        content.addWidget(self.habit_banner)

        # Compact Universal Desktop Guide Card (synced with UniversalGuidePage when active)
        self.ug_card = QFrame()
        self.ug_card.setObjectName("UgDockCard")
        self.ug_card.setProperty("card", True)
        ug_lay = QVBoxLayout(self.ug_card)
        ug_lay.setContentsMargins(10, 8, 10, 8)
        ug_lay.setSpacing(6)
        ug_head = QHBoxLayout()
        ug_head.setContentsMargins(0, 0, 0, 0)
        ug_head.setSpacing(6)
        ug_head.addWidget(self._label("桌面指引", name="E18CardTitle"))
        self.ug_step_badge = self._label("步骤 1/1", name="E18StepBadge")
        ug_head.addWidget(self.ug_step_badge)
        ug_head.addStretch(1)
        ug_lay.addLayout(ug_head)
        self.ug_window_label = self._label("", name="E18Muted")
        ug_lay.addWidget(self.ug_window_label)
        self.ug_step_title = self._label("", name="E18CardTitle")
        ug_lay.addWidget(self.ug_step_title)
        self.ug_step_detail = self._label("", name="E18Muted")
        ug_lay.addWidget(self.ug_step_detail)
        ug_btns = QGridLayout()
        ug_btns.setContentsMargins(0, 0, 0, 0)
        ug_btns.setHorizontalSpacing(5)
        ug_btns.setVerticalSpacing(5)
        self.ug_prev_btn = QPushButton("上一步")
        self.ug_prev_btn.setProperty("role", "ghost")
        self.ug_prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ug_prev_btn.clicked.connect(lambda: self._invoke_ug("prev"))
        self.ug_next_btn = QPushButton("下一步")
        self.ug_next_btn.setProperty("role", "soft")
        self.ug_next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ug_next_btn.clicked.connect(lambda: self._invoke_ug("next"))
        self.ug_spotlight_btn = QPushButton("高亮本步")
        self.ug_spotlight_btn.setProperty("role", "accent")
        self.ug_spotlight_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ug_spotlight_btn.clicked.connect(lambda: self._invoke_ug("spotlight"))
        self.ug_end_btn = QPushButton("结束指引")
        self.ug_end_btn.setProperty("role", "danger")
        self.ug_end_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ug_end_btn.clicked.connect(lambda: self._invoke_ug("end"))
        for idx, btn in enumerate((self.ug_prev_btn, self.ug_next_btn, self.ug_spotlight_btn, self.ug_end_btn)):
            btn.setMinimumWidth(0)
            ug_btns.addWidget(btn, idx // 2, idx % 2)
        ug_lay.addLayout(ug_btns)
        self.ug_card.setVisible(False)
        content.addWidget(self.ug_card)

        # Compact Cross-App Task Chain Card (single-row bar when idle; auto-expands when active)
        self.chain_card = QFrame()
        self.chain_card.setObjectName("ChainCard")
        self.chain_card.setProperty("card", True)
        chain_lay = QVBoxLayout(self.chain_card)
        chain_lay.setContentsMargins(10, 7, 10, 7)
        chain_lay.setSpacing(6)
        chain_head = QHBoxLayout()
        chain_head.setContentsMargins(0, 0, 0, 0)
        chain_head.setSpacing(6)
        chain_head.addWidget(self._label("跨应用任务流", name="E18CardTitle"), 1)
        self.chain_start_btn = QPushButton("开启接力 ▸")
        self.chain_start_btn.setProperty("role", "soft")
        self.chain_start_btn.setToolTip("启动 Excel→Word→浏览器跨应用接力引导")
        self.chain_start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chain_start_btn.clicked.connect(self.chain_create_requested.emit)
        chain_head.addWidget(self.chain_start_btn)
        chain_lay.addLayout(chain_head)
        self.chain_status_label = self._label("未启动任务流", name="E18Muted")
        chain_lay.addWidget(self.chain_status_label)
        self.chain_btns_widget = QWidget()
        chain_btns = QHBoxLayout(self.chain_btns_widget)
        chain_btns.setContentsMargins(0, 0, 0, 0)
        chain_btns.setSpacing(5)
        self.chain_advance_btn = QPushButton("完成切换下一步")
        self.chain_advance_btn.setProperty("role", "primary")
        self.chain_advance_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chain_advance_btn.clicked.connect(self.chain_advance_requested.emit)
        self.chain_skip_btn = QPushButton("跳过")
        self.chain_skip_btn.setProperty("role", "ghost")
        self.chain_skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chain_skip_btn.clicked.connect(self.chain_skip_requested.emit)
        self.chain_reset_btn = QPushButton("重置")
        self.chain_reset_btn.setProperty("role", "ghost")
        self.chain_reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chain_reset_btn.clicked.connect(self.chain_reset_requested.emit)
        for btn in (self.chain_advance_btn, self.chain_skip_btn, self.chain_reset_btn):
            btn.setMinimumWidth(0)
            chain_btns.addWidget(btn)
        chain_lay.addWidget(self.chain_btns_widget)
        self.set_chain(None)
        content.addWidget(self.chain_card)

        self.chat_status_label = self._label("")
        self.chat_status_label.setObjectName("E18Muted")
        self.chat_status_label.setMinimumHeight(40)
        self.chat_status_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        divider = QFrame()
        divider.setObjectName("DockDivider")
        divider.setFixedHeight(1)
        content.addWidget(divider)
        content.addWidget(self._label("安排下一步 / 随时问我", name="E18CardTitle"))
        content.addWidget(self.chat_status_label)

        self.messages_layout = QVBoxLayout()
        self.messages_layout.setSpacing(6)
        content.addLayout(self.messages_layout)
        content.addStretch(1)
        self.body.setWidget(content_widget)
        expanded.addWidget(self.body, 1)

        # Unified rounded pill composer
        composer = QFrame()
        composer.setObjectName("DockComposer")
        composer_layout = QHBoxLayout(composer)
        composer_layout.setContentsMargins(12, 4, 4, 4)
        composer_layout.setSpacing(6)
        self.question = ImeSafeLineEdit()
        self.question.setMaxLength(1200)
        self.question.setPlaceholderText("安排下一步指示，或向 FollowMe 提问…")
        self.question.setAccessibleName("向 FollowMe 提问")
        composer_layout.addWidget(self.question, 1)
        self.send_question = QPushButton("↑")
        self.send_question.setObjectName("DockSend")
        self.send_question.setFixedSize(26, 26)
        self.send_question.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_question.setAccessibleName("发送问题")
        self.send_question.setToolTip("发送")
        self.send_question.setProperty("role", "primary")
        self.send_question.clicked.connect(self._send_question)
        self.question.returnPressed.connect(self._send_question)
        self.question.textChanged.connect(self.refresh)
        composer_layout.addWidget(self.send_question)
        expanded.addWidget(composer)

        self.reconnect = QPushButton("重新选择工作簿")
        self.reconnect.setProperty("role", "soft")
        self.reconnect.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reconnect.clicked.connect(lambda: owner.end_session(True))
        expanded.addWidget(self.reconnect)

        navigation = QHBoxLayout()
        navigation.setSpacing(6)
        self.switch_universal = QPushButton("桌面指引")
        self.switch_universal.setProperty("role", "ghost")
        self.switch_universal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_universal.clicked.connect(lambda: owner.corner_quick_action("universal"))
        self.open_chat = QPushButton("对话")
        self.open_chat.setProperty("role", "ghost")
        self.open_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_chat.clicked.connect(owner.show_chat)
        self.open_settings = QPushButton("设置")
        self.open_settings.setProperty("role", "ghost")
        self.open_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_settings.clicked.connect(owner.show_settings)
        self.end_task = QPushButton("结束")
        self.end_task.setProperty("role", "danger")
        self.end_task.setCursor(Qt.CursorShape.PointingHandCursor)
        self.end_task.clicked.connect(lambda: owner.end_session())
        navigation.addWidget(self.switch_universal, 1)
        navigation.addWidget(self.open_chat, 1)
        navigation.addWidget(self.open_settings, 1)
        navigation.addWidget(self.end_task, 1)
        expanded.addLayout(navigation)

        # Auxiliary compact popovers owned by the corner dock
        self.whisper_popup = WhisperHintBubble(self)
        self.whisper_popup.guide_requested.connect(self._on_corner_guide)
        self.whisper_popup.dismissed.connect(self._on_whisper_dismissed)
        self.whisper_popup.mute_window_requested.connect(self._on_whisper_mute_window)
        self.clarify_popup = ClarifyMiniPopover(self)
        self.clarify_popup.action_chosen.connect(self._on_clarify_action)

        # Quiet idle opacity timer (gentle 85% translucency when docked in corner & untouched)
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(1600)
        self._idle_timer.timeout.connect(self._apply_idle_opacity)

        if hasattr(owner, "create_chain"):
            self.chain_create_requested.connect(lambda: owner.create_chain("excel_word_browser"))
        if hasattr(owner, "advance_chain"):
            self.chain_advance_requested.connect(owner.advance_chain)
        if hasattr(owner, "skip_chain"):
            self.chain_skip_requested.connect(owner.skip_chain)
        if hasattr(owner, "reset_chain"):
            self.chain_reset_requested.connect(owner.reset_chain)
        if hasattr(owner, "dismiss_habit"):
            self.habit_dismiss_requested.connect(owner.dismiss_habit)

        self.apply_theme(self._theme)
        owner.presentation_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------
    # Corner Micro-Dock Actions (Hint / Guide / Clarify / Magnetic Snap)
    # ------------------------------------------------------------------
    def _on_corner_hint(self):
        if self.disposed or self.owner is None:
            return
        self.clarify_popup.hide()
        if self.whisper_popup.isVisible():
            self.whisper_popup.hide()
            return
        if hasattr(self.owner, "_guardian_tick") and getattr(self.owner, "_guardian", None) is not None:
            if self.owner._guardian.enabled and self.owner._guardian.last_window is None:
                self.owner._guardian_tick()
        title, body, can_guide = self.owner.corner_hint_summary()
        self._set_opacity_smooth(1.0)
        self.whisper_popup.show_hint(title, body, can_guide=can_guide)

    def _on_whisper_dismissed(self, key):
        if not self.disposed and self.owner is not None and hasattr(self.owner, "_guardian"):
            self.owner._guardian.dismiss(key)

    def _on_whisper_mute_window(self, hwnd):
        if not self.disposed and self.owner is not None and hasattr(self.owner, "_guardian"):
            self.owner._guardian.mute_window(hwnd)

    def show_proactive_whisper(self, spec):
        """Auto-pop lightweight Whisper bubble above corner pill on detected error or prolonged idle."""
        if self.disposed or not isinstance(spec, dict):
            return
        self.clarify_popup.hide()
        self._set_opacity_smooth(1.0)
        win_hwnd = spec.get("hwnd") or ((spec.get("window") or {}).get("hwnd") if isinstance(spec.get("window"), dict) else 0)
        self.whisper_popup.show_hint(
            spec.get("title", "轻量提醒"),
            spec.get("message", ""),
            can_guide=bool(spec.get("can_guide")),
            popup_key=spec.get("key", ""),
            popup_hwnd=int(win_hwnd or 0),
            duration_ms=9500,
        )

    def _on_corner_guide(self):
        if self.disposed or self.owner is None:
            return
        self.whisper_popup.hide()
        result = self.owner.corner_guide_action()
        if result.get("guided"):
            self.clarify_popup.hide()
            return
        self._set_opacity_smooth(1.0)
        self.clarify_popup.present(
            result.get("reason", ""),
            reason_kind=result.get("reason_kind", "no_target"),
            fg_window=result.get("fg_window"),
            suggestions=result.get("suggestions"),
        )

    def _on_clarify_action(self, action_key, text):
        if self.disposed or self.owner is None:
            return
        msg = self.owner.corner_quick_action(action_key, text)
        if msg and self._folded and self.isVisible():
            self.whisper_popup.show_hint("已处理", msg, can_guide=False)

    def hide_popovers(self):
        if hasattr(self, "whisper_popup"):
            self.whisper_popup.hide()
        if hasattr(self, "clarify_popup"):
            self.clarify_popup.hide()

    def dock_to_corner(self):
        screen = self.screen() or (self.owner.screen() if self.owner is not None else None)
        if screen is None:
            return
        area = screen.availableGeometry()
        x = area.right() - self.width() - EDGE_MARGIN
        y = area.bottom() - self.height() - EDGE_MARGIN
        self.move(x, y)

    def animate_entrance(self):
        """Gentle Apple-style slide-up + fade-in when entering the corner companion."""
        if self._enter_anim is not None:
            try:
                self._enter_anim.stop()
                self._enter_anim.deleteLater()
            except RuntimeError:
                pass
            self._enter_anim = None
        end_pos = self.pos()
        start_pos = QPoint(end_pos.x(), end_pos.y() + 14)
        target_opacity = 1.0 if (not self._folded or self._hovered) else IDLE_OPACITY
        self.setWindowOpacity(0.0)
        self.move(start_pos)
        self.show()
        group = QParallelAnimationGroup(self)
        p_anim = QPropertyAnimation(self, b"pos", group)
        p_anim.setDuration(220)
        p_anim.setStartValue(start_pos)
        p_anim.setEndValue(end_pos)
        p_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        o_anim = QPropertyAnimation(self, b"windowOpacity", group)
        o_anim.setDuration(200)
        o_anim.setStartValue(0.0)
        o_anim.setEndValue(target_opacity)
        o_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(p_anim)
        group.addAnimation(o_anim)
        self._enter_anim = group
        group.start()

    def snap_to_nearest_edge(self):
        screen = self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        mid_x = self.x() + self.width() // 2
        if mid_x < area.center().x():
            target_x = area.left() + EDGE_MARGIN
        else:
            target_x = area.right() - self.width() - EDGE_MARGIN
        target_y = max(area.top() + EDGE_MARGIN, min(self.y(), area.bottom() - self.height() - EDGE_MARGIN))
        target = QPoint(target_x, target_y)
        if target == self.pos():
            return
        if self._snap_anim is not None:
            self._snap_anim.stop()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(180)
        anim.setStartValue(self.pos())
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._snap_anim = anim
        anim.start()

    def _set_opacity_smooth(self, value):
        target = max(0.5, min(1.0, float(value)))
        if abs(self.windowOpacity() - target) < 0.01:
            return
        if self._opacity_anim is not None:
            self._opacity_anim.stop()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(150)
        anim.setStartValue(self.windowOpacity())
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._opacity_anim = anim
        anim.start()

    def _apply_idle_opacity(self):
        if (self._folded and not self._hovered
                and not self.whisper_popup.isVisible()
                and not self.clarify_popup.isVisible()):
            self._set_opacity_smooth(IDLE_OPACITY)

    def enterEvent(self, event):
        self._hovered = True
        self._idle_timer.stop()
        self._set_opacity_smooth(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        if self._folded:
            self._idle_timer.start()
        super().leaveEvent(event)

    # ------------------------------------------------------------------
    # Fold / Unfold State Machine (Anchors Bottom-Right Smoothly!)
    # ------------------------------------------------------------------
    def _stop_fold_anim(self):
        if self._fold_anim is not None:
            try:
                self._fold_anim.stop()
                self._fold_anim.deleteLater()
            except RuntimeError:
                pass
            self._fold_anim = None
        if self._fold_effect_target is not None:
            try:
                self._fold_effect_target.setGraphicsEffect(None)
            except RuntimeError:
                pass
            self._fold_effect_target = None

    def _anchored_rect(self, anchor_br: QPoint, width: int, height: int) -> QRect:
        screen = self.screen()
        x = anchor_br.x() - width + 1
        y = anchor_br.y() - height + 1
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 8, min(x, area.right() - width - 8))
            y = max(area.top() + 8, min(y, area.bottom() - height - 8))
        return QRect(x, y, width, height)

    def set_folded(self, folded, *, animate=True):
        folded = bool(folded)
        if folded == self._folded:
            if folded:
                self._idle_timer.start()
            return
        self._stop_fold_anim()
        old_br = self.frameGeometry().bottomRight()
        self.hide_popovers()
        self._folded = folded
        if folded:
            if self.width() >= 300 and self.height() >= 380:
                self._expanded_size = self.size()
            self.surface.setVisible(False)
            self.expanded.setVisible(False)
            self.corner_pill.setVisible(True)
            self.setMinimumSize(184, 54)
            self.setMaximumSize(240, 62)
            self.adjustSize()
            new_w = max(192, self.sizeHint().width())
            new_h = max(56, self.sizeHint().height())
            end_geo = self._anchored_rect(old_br, new_w, new_h)
            target_opacity = 1.0 if self._hovered else IDLE_OPACITY
            if animate and self.isVisible():
                # Fixed final size + GPU-composited DWM pos/opacity glide (zero Win32 layered resize flicker)
                start_pos = QPoint(end_geo.x(), end_geo.y() - 6)
                self.setGeometry(QRect(start_pos, end_geo.size()))
                self.setWindowOpacity(0.55)
                group = QParallelAnimationGroup(self)
                pos_anim = QPropertyAnimation(self, b"pos", group)
                pos_anim.setDuration(150)
                pos_anim.setStartValue(start_pos)
                pos_anim.setEndValue(end_geo.topLeft())
                pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                group.addAnimation(pos_anim)

                op_anim = QPropertyAnimation(self, b"windowOpacity", group)
                op_anim.setDuration(150)
                op_anim.setStartValue(0.55)
                op_anim.setEndValue(1.0)
                op_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                group.addAnimation(op_anim)

                def _finish_fold():
                    try:
                        self.move(end_geo.topLeft())
                        self._fold_anim = None
                        if not self._hovered:
                            self._idle_timer.start()
                    except RuntimeError:
                        pass

                group.finished.connect(_finish_fold)
                self._fold_anim = group
                group.start()
            else:
                self.resize(new_w, new_h)
                if self.isVisible():
                    self._keep_anchor(old_br)
                self.setWindowOpacity(target_opacity)
        else:
            self._idle_timer.stop()
            self.corner_pill.setVisible(False)
            self.surface.setVisible(True)
            self.expanded.setVisible(True)
            exp_w = max(320, self._expanded_size.width())
            exp_h = max(420, self._expanded_size.height())
            self.setMinimumSize(320, 420)
            self.setMaximumSize(16777215, 16777215)
            end_geo = self._anchored_rect(old_br, exp_w, exp_h)
            if animate and self.isVisible():
                # Fixed final size laid out once + gentle 10px pop-in (zero text reflow/flash)
                start_pos = QPoint(end_geo.x(), end_geo.y() + 10)
                self.setGeometry(QRect(start_pos, end_geo.size()))
                self.setWindowOpacity(0.25)
                group = QParallelAnimationGroup(self)
                pos_anim = QPropertyAnimation(self, b"pos", group)
                pos_anim.setDuration(170)
                pos_anim.setStartValue(start_pos)
                pos_anim.setEndValue(end_geo.topLeft())
                pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                group.addAnimation(pos_anim)

                op_anim = QPropertyAnimation(self, b"windowOpacity", group)
                op_anim.setDuration(165)
                op_anim.setStartValue(0.25)
                op_anim.setEndValue(1.0)
                op_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                group.addAnimation(op_anim)

                def _finish_unfold():
                    try:
                        self.move(end_geo.topLeft())
                        self.setWindowOpacity(1.0)
                        self._fold_anim = None
                    except RuntimeError:
                        pass

                group.finished.connect(_finish_unfold)
                self._fold_anim = group
                group.start()
            else:
                self.setWindowOpacity(1.0)
                self.resize(self._expanded_size)
                if self.isVisible():
                    self._keep_anchor(old_br)
        self.update()

    def _keep_anchor(self, anchor_br: QPoint):
        screen = self.screen()
        x = anchor_br.x() - self.width() + 1
        y = anchor_br.y() - self.height() + 1
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 8, min(x, area.right() - self.width() - 8))
            y = max(area.top() + 8, min(y, area.bottom() - self.height() - 8))
        self.move(x, y)

    def toggle_fold(self):
        self.set_folded(not self._folded)

    # ------------------------------------------------------------------
    # Presentation & Painting
    # ------------------------------------------------------------------
    def _label(self, text, *, name=""):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label

    def _button(self, key, title, *, role="soft", accept=False):
        button = QPushButton(title)
        button.setProperty("role", role)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumWidth(0)
        if accept:
            button.clicked.connect(lambda _=False: self._invoke("next_step"))
        else:
            button.clicked.connect(lambda _=False, target=key: self._invoke(target))
        self.buttons[key] = button
        return button

    def _invoke_ug(self, action):
        if self.disposed or self.owner is None:
            return
        ug = getattr(self.owner, "universal_guide_page", None)
        if ug is None:
            return
        if action == "prev":
            ug._move_step(-1)
        elif action == "next":
            ug._move_step(1)
        elif action == "spotlight":
            ug.start_spotlight()
        elif action == "end":
            ug.clear_session()
        self.refresh()

    def _invoke(self, key):
        if self.disposed or self.owner is None:
            return
        control = self.owner.buttons[key]
        if control.isEnabled():
            control.click()
        else:
            self.refresh()

    def apply_theme(self, theme="light"):
        self._theme = "dark" if theme == "dark" else "light"
        self.setStyleSheet(build_dock_stylesheet(self._theme))
        apply_widget_style(self, self._theme)
        self._glyph.set_theme(self._theme)
        self.pill_icon_btn.glyph.set_theme(self._theme)
        t = tokens(self._theme)
        guide_btn = self.buttons.get("guide_now")
        if guide_btn is not None:
            guide_btn.setIcon(ds_icon("crosshair", "#FFFFFF", 14))
            guide_btn.setIconSize(QSize(14, 14))
        self.pill_guide_btn.setIcon(ds_icon("crosshair", "#FFFFFF", 13))
        self.pill_guide_btn.setIconSize(QSize(13, 13))
        self.whisper_popup.apply_theme(self._theme)
        self.clarify_popup.apply_theme(self._theme)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        r, g, b = tokens(self._theme)["shadow"]
        active_surface = self.corner_pill if self._folded else self.surface
        radius = 23.0 if self._folded else 16.0
        card = QRectF(active_surface.geometry())
        for spread, alpha in ((6, 4), (4, 8), (2, 12)):
            painter.setBrush(QColor(r, g, b, alpha))
            painter.drawRoundedRect(
                card.adjusted(-spread, -spread + 2, spread, spread + 2),
                radius + spread * 0.4,
                radius + spread * 0.4,
            )
        painter.end()

    def refresh(self):
        if self.disposed:
            return
        view = self.owner.floating_view()
        has_excel_task = bool(self.owner._state.get("task_id"))
        ug = view.get("universal_guide") or {}
        ug_active = bool(ug.get("active")) and not has_excel_task
        self.reconnect.setVisible(has_excel_task and not self.owner.reconnect.isHidden())
        self.end_task.setVisible(has_excel_task)
        self.end_task.setEnabled(not self.owner._closing)
        self.safety_widget.setVisible(has_excel_task)
        self.excel_tools_widget.setVisible(has_excel_task)
        self.excel_actions_widget.setVisible(not ug_active)
        self.open_chat.setVisible(has_excel_task)
        if has_excel_task:
            self.task_label.setText(view["task"])
        elif ug_active:
            self.task_label.setText((ug.get("goal") or ug.get("window_title") or "桌面应用指引")[:70])
        else:
            self.task_label.setText("全桌面随行伴侣")
        self.ug_card.setVisible(ug_active)
        if ug_active:
            idx = int(ug.get("step_index", 0) or 0)
            total = int(ug.get("total_steps", 0) or 0)
            self.ug_step_badge.setText(f"步骤 {idx + 1}/{total}")
            win_title = str(ug.get("window_title") or "").strip()
            self.ug_window_label.setText(f"目标窗口：{win_title[:36]}" if win_title else "")
            self.ug_window_label.setVisible(bool(win_title))
            self.ug_step_title.setText(str(ug.get("title") or "下一步"))
            detail = str(ug.get("instruction") or "")
            if ug.get("done_when"):
                detail += f"\n完成标志：{ug['done_when']}"
            self.ug_step_detail.setText(detail)
            self.ug_prev_btn.setEnabled(idx > 0)
            self.ug_next_btn.setEnabled(idx + 1 < total)
            self.ug_spotlight_btn.setText("高亮本步" if ug.get("target_control") else "查看本步说明")
            self.ug_spotlight_btn.setEnabled(True)
            self.ug_end_btn.setEnabled(True)
        self.screen_label.setText(view["screen"])
        self.permission_label.setText(view["permissions"])
        self.screen_label.setVisible(has_excel_task)
        self.permission_label.setVisible(has_excel_task)
        status_text = view["status"]
        # Prevent status_label height churn during silent background observation polls
        is_bg_poll = bool(getattr(self.owner, "_background_read", False))
        if not (is_bg_poll and self.status_label.text() and "失败" not in status_text and "错误" not in status_text):
            self.status_label.setText(status_text)
        idle_excel_boilerplate = (
            not has_excel_task
            and "无任务" in status_text
            and "CLEANUP_UNCONFIRMED" not in status_text
            and "失败" not in status_text
            and "错误" not in status_text
        )
        self.status_label.setVisible(bool(self.status_label.text()) and not idle_excel_boilerplate)
        self.buttons["analyze"].setText("重试分析当前观测" if view.get("retry_analysis") else "分析表格，获取建议")
        self.buttons["analyze"].setToolTip(view["chat_status"])
        self.understanding_label.setText(view.get("understanding", ""))
        self.evidence_label.setText(view.get("read_summary") or view.get("evidence", ""))
        self.usage_label.setText(view.get("usage", ""))
        self.understanding_label.setVisible(bool(view.get("understanding")))
        self.evidence_label.setVisible(bool(self.evidence_label.text()))
        self.evidence_label.setToolTip(view.get("usage", ""))
        self.advice_label.setText(view["advice"])
        self.advice_label.setVisible(bool(view["advice"]))
        self.buttons["end_guidance"].setVisible(view["enabled"]["end_guidance"])
        # Keep chat_status_label steady during transient background polls so Q&A bubbles never bounce vertically
        if not (is_bg_poll and self.chat_status_label.text() and not getattr(self.owner, "_queued_question", None)):
            self.chat_status_label.setText(view["chat_status"])
        if view.get("needs_clarification"):
            self.question.setPlaceholderText("回复上面的澄清问题，或继续提问…")
        elif ug_active:
            self.question.setPlaceholderText("针对当前桌面指引窗口随时提问…")
        else:
            self.question.setPlaceholderText("安排下一步指示，或向 FollowMe 提问…")
        self.invitation_label.setText(view["invitation"])
        self.invitation_label.setVisible(bool(view["invitation"]) and not self.owner._closing and not self.owner._stop_pending)
        self.send_question.setEnabled(view["can_chat"] and bool(self.question.text().strip()))
        self.question.setEnabled(not self.owner._busy and not bool(ug.get("busy")) and not self.owner._closing)
        self.question.setToolTip(view["chat_status"])
        self.send_question.setToolTip("发送问题" if view["can_chat"] else view["chat_status"])
        self.open_chat.setEnabled(not self.owner._closing)
        self.open_settings.setEnabled(not self.owner._closing)
        for key, button in self.buttons.items():
            if key == "accept_step":
                button.setEnabled(bool(view["enabled"].get("next_step")))
            else:
                button.setEnabled(view["enabled"][key])

        # Quiet zero-interruption status beacon on the corner icon + guardian toggle label
        tone = self.owner.corner_status_tone()
        self.pill_icon_btn.glyph.set_status_dot(tone)
        guardian = getattr(self.owner, "_guardian", None)
        if guardian is not None and hasattr(self, "guardian_pill"):
            self.guardian_pill.setText("全桌面守护:开" if guardian.enabled else "全桌面守护:关")
        if hasattr(self, "telemetry_bar"):
            tele = view.get("telemetry")
            self.telemetry_bar.update_telemetry(tele)
            has_tele_activity = isinstance(tele, dict) and any(
                int(tele.get(k) or 0) > 0 for k in ("redacted_count", "token_savings_pct", "l1_hits", "l2_hits")
            )
            self.telemetry_bar.setVisible(has_excel_task or has_tele_activity)
        if "chain" in view:
            self.set_chain(view.get("chain"))
        if "habits" in view:
            self.set_habits(view.get("habits"))

        messages = view["messages"]
        if messages != self._messages:
            self._messages = messages
            while self.messages_layout.count():
                item = self.messages_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            for index, text in enumerate(messages):
                is_user = text.startswith(("你：", "你（")) or (
                    not text.startswith(("FollowMe", "真实", "离线")) and index % 2 == 0
                )
                message = self._label(text)
                message.setProperty("message", "user" if is_user else "assistant")
                if is_user:
                    fm = message.fontMetrics()
                    max_w = 248
                    ideal_w = fm.horizontalAdvance(text) + 28
                    if ideal_w <= max_w:
                        message.setWordWrap(False)
                        message.setMaximumWidth(max_w)
                    else:
                        message.setWordWrap(True)
                        message.setFixedWidth(max_w)
                        # Measure exact wrapped height so AlignRight never clips vertically
                        rect = fm.boundingRect(0, 0, max_w - 22, 1000, Qt.TextFlag.TextWordWrap, text)
                        message.setMinimumHeight(rect.height() + 18)
                    self.messages_layout.addWidget(message, 0, Qt.AlignmentFlag.AlignRight)
                else:
                    message.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                    self.messages_layout.addWidget(message)
            if messages:
                last_w = self.messages_layout.itemAt(len(messages) - 1).widget()
                if last_w is not None:
                    self.body.ensureWidgetVisible(last_w)

    def _on_habit_dismiss(self):
        if self._active_habit_id:
            self.habit_dismiss_requested.emit(self._active_habit_id)

    def set_habits(self, habits):
        items = [h for h in (habits or []) if isinstance(h, dict) and h.get("prevention_tip")]
        if not items:
            self._active_habit_id = ""
            self.habit_label.setText("")
            self.habit_banner.setVisible(False)
            return
        top = items[0]
        self._active_habit_id = str(top.get("pattern_id") or "")
        tip = str(top.get("prevention_tip") or "")
        self.habit_label.setText(f"防错习惯：{tip}")
        self.habit_banner.setVisible(True)

    def set_chain(self, chain):
        if not isinstance(chain, dict) or not chain.get("steps"):
            self.chain_status_label.setText("未启动跨应用流，可一键开启 Excel→Word→浏览器接力。")
            self.chain_status_label.setVisible(False)
            self.chain_start_btn.setVisible(True)
            self.chain_start_btn.setEnabled(True)
            self.chain_btns_widget.setVisible(False)
            for btn in (self.chain_advance_btn, self.chain_skip_btn, self.chain_reset_btn):
                btn.setVisible(False)
                btn.setEnabled(False)
            return
        steps = chain.get("steps") or []
        idx = int(chain.get("current_index", 0) or 0)
        total = len(steps)
        status = str(chain.get("status") or "active")
        self.chain_start_btn.setVisible(False)
        self.chain_status_label.setVisible(True)
        self.chain_btns_widget.setVisible(True)
        for btn in (self.chain_advance_btn, self.chain_skip_btn, self.chain_reset_btn):
            btn.setVisible(True)
        if status in ("completed", "skipped") or idx >= total:
            completed_cnt = sum(1 for s in steps if isinstance(s, dict) and s.get("status") == "completed")
            skipped_cnt = sum(1 for s in steps if isinstance(s, dict) and s.get("status") == "skipped")
            if completed_cnt == 0 and skipped_cnt == total:
                self.chain_status_label.setText(f"已跳过全部 {total} 步跨应用任务流（未完成任何步骤）。")
            elif skipped_cnt > 0:
                self.chain_status_label.setText(f"跨应用任务流已结束：完成 {completed_cnt} 步，跳过 {skipped_cnt} 步。")
            else:
                self.chain_status_label.setText(f"已完成全部 {total} 步跨应用任务流。")
            self.chain_advance_btn.setEnabled(False)
            self.chain_skip_btn.setEnabled(False)
            self.chain_reset_btn.setEnabled(True)
        else:
            step = steps[idx]
            app_label = step.get("app_label") or step.get("app_category") or "应用"
            note = step.get("handoff_note") or step.get("goal") or ""
            self.chain_status_label.setText(f"步骤 {idx + 1}/{total} · {app_label}\n{note}".strip())
            self.chain_advance_btn.setEnabled(True)
            self.chain_skip_btn.setEnabled(True)
            self.chain_reset_btn.setEnabled(True)

    def _send_question(self):
        if not self.disposed and self.owner.submit_question(self.question.text()):
            self.question.clear()

    def _show_main(self):
        if not self.disposed:
            self.hide_popovers()
            self.hide()
            ug = getattr(self.owner, "universal_guide_page", None)
            if self.owner._state.get("task_id"):
                page = "current"
            elif ug is not None and getattr(ug, "_steps", None):
                page = "universal"
            else:
                page = "new"
            self.owner.e18_show_page(page)
            self.owner._restore_from_background()

    def closeEvent(self, event):
        event.ignore()
        self.hide_popovers()
        self.hide()
        if self.owner.isMinimized() or not self.owner.isVisible():
            self._show_main()

    def dispose(self):
        if self.disposed:
            return
        self._idle_timer.stop()
        self._stop_fold_anim()
        for anim in (self._snap_anim, self._opacity_anim, self._enter_anim):
            if anim is not None:
                try:
                    anim.stop()
                    anim.deleteLater()
                except RuntimeError:
                    pass
        self._snap_anim = self._opacity_anim = self._enter_anim = None
        self.whisper_popup.stop_animation()
        self.clarify_popup.stop_animation()
        self.hide_popovers()
        self.whisper_popup.deleteLater()
        self.clarify_popup.deleteLater()
        self.owner.presentation_changed.disconnect(self.refresh)
        self.disposed = True
        self.hide()
        self.owner = None
        self.deleteLater()
