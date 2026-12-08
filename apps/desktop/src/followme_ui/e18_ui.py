"""FollowMe Studio UI shell — frameless warm minimalism.

This module only builds presentation, custom frameless window chrome, and smooth
visual transitions. Every task action still goes through TaskSetupWindow/client/service.
"""
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QSize, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .design_system import (
    BrandGlyph, SmoothPageStack, apply_widget_style, attach_smooth_tab_transition,
    brand_app_icon, build_stylesheet, icon as ds_icon, smooth_scroll_to, tokens,
)
from .qt_input import ImeSafeLineEdit

STYLE = build_stylesheet("light")


def _repolish(widget):
    if widget is None:
        return
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _label(text="", *, name="", wrap=False, muted=False, chip=False, tone=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    if name:
        label.setObjectName(name)
    if muted:
        label.setObjectName("E18Muted")
    if chip:
        label.setProperty("chip", True)
        if tone:
            label.setProperty("tone", tone)
    return label


def _button(text, *, role="soft", clicked=None, name="", icon_name="", theme="light"):
    button = QPushButton(text)
    button.setProperty("role", role)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if name:
        button.setObjectName(name)
    if icon_name:
        button.setProperty("icon_name", icon_name)
        _apply_button_icon(button, theme)
    if clicked is not None:
        button.clicked.connect(clicked)
    return button


def _apply_button_icon(button, theme="light"):
    name = button.property("icon_name")
    if not name:
        return
    t = tokens(theme)
    role = button.property("role")
    active = bool(button.property("active"))
    if role == "primary":
        color = t["primary_ink"]
    elif role == "accent":
        color = "#FFFFFF"
    elif role == "nav":
        color = t["ink"] if active else t["ink_secondary"]
    elif role == "danger":
        color = t["bad_ink"]
    else:
        color = t["ink_secondary"]
    size = int(button.property("icon_px") or 15)
    button.setIcon(ds_icon(name, color, size))
    button.setIconSize(QSize(size, size))


def _card(*, name=""):
    frame = QFrame()
    frame.setProperty("card", True)
    if name:
        frame.setObjectName(name)
    return frame


def _divider():
    line = QFrame()
    line.setObjectName("E18SidebarDivider")
    return line


class _ComposerFocusWatcher(QObject):
    """Reflect editor focus cleanly onto the surrounding rounded composer card."""

    def __init__(self, card, parent=None):
        super().__init__(parent)
        self._card = card

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.FocusIn:
            self._card.setProperty("focused", True)
            _repolish(self._card)
        elif kind == QEvent.Type.FocusOut:
            self._card.setProperty("focused", False)
            _repolish(self._card)
        elif kind == QEvent.Type.KeyPress:
            if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                owner = self._card.window()
                if owner is not None and hasattr(owner, "e18_create") and owner.e18_create.isEnabled():
                    owner.e18_create.click()
                    return True
        return False


class _WindowChromeWatcher(QObject):
    """Handle responsive slim sidebar, frameless edge resize, and maximize rounding."""

    EDGE = 7

    def __init__(self, window, sidebar, outer_layout, frame, titlebar, bottombar):
        super().__init__(window)
        self._win = window
        self._sidebar = sidebar
        self._outer = outer_layout
        self._frame = frame
        self._titlebar = titlebar
        self._bottombar = bottombar

    def _edges_at(self, pos: QPoint):
        if self._win.isMaximized():
            return Qt.Edge(0)
        w, h = self._win.width(), self._win.height()
        m = self.EDGE
        edges = Qt.Edge(0)
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= w - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= h - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _cursor_for(self, edges):
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def sync_maximized_chrome(self):
        is_max = self._win.isMaximized()
        margin = 0 if is_max else 5
        self._outer.setContentsMargins(margin, margin, margin, margin)
        for widget in (self._frame, self._titlebar, self._sidebar, self._bottombar):
            if widget is not None:
                widget.setProperty("maximized", is_max)
                _repolish(widget)
        max_btn = getattr(self._win, "e18_max_btn", None)
        if max_btn is not None:
            max_btn.setProperty("icon_name", "restore" if is_max else "maximize")
            max_btn.setToolTip("还原窗口" if is_max else "最大化")
            _apply_button_icon(max_btn, getattr(self._win, "_ui_theme", "light"))

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.Resize:
            target = 142 if self._win.width() < 760 else 166
            if self._sidebar.width() != target:
                self._sidebar.setFixedWidth(target)
        elif kind == QEvent.Type.WindowStateChange:
            self.sync_maximized_chrome()
        elif kind == QEvent.Type.MouseMove and not (event.buttons() & Qt.MouseButton.LeftButton):
            edges = self._edges_at(event.position().toPoint())
            cur = self._cursor_for(edges)
            if edges:
                self._win.setCursor(cur)
            else:
                self._win.unsetCursor()
        elif kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            edges = self._edges_at(event.position().toPoint())
            if edges and self._win.windowHandle() is not None:
                if self._win.windowHandle().startSystemResize(edges):
                    return True
        return False


class _TitleBar(QFrame):
    """Minimal integrated custom titlebar with smooth native drag and double-click maximize."""

    def __init__(self, window, theme="light"):
        super().__init__()
        self._win = window
        self._drag_offset = None
        self.setObjectName("E18TitleBar")
        self.setFixedHeight(38)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 8, 0)
        row.setSpacing(6)

        self._glyph = BrandGlyph(20, theme)
        row.addWidget(self._glyph)
        title = _label("FollowMe", name="E18BrandName")
        row.addWidget(title)
        window.e18_title_status = _label("", muted=True)
        row.addWidget(window.e18_title_status)
        row.addStretch(1)

        # Quick theme toggle in titlebar (clean, zero sidebar bloat)
        window.e18_theme_toggle = _button(
            "",
            role="ghost",
            icon_name="moon",
            name="TitleWinBtn",
            theme=theme,
            clicked=lambda: toggle_theme(window),
        )
        window.e18_theme_toggle.setProperty("icon_px", 14)
        window.e18_theme_toggle.setFixedSize(28, 26)
        window.e18_theme_toggle.setToolTip("切换深浅主题")
        window.e18_theme_toggle.setAccessibleName("切换界面主题")
        _apply_button_icon(window.e18_theme_toggle, theme)
        row.addWidget(window.e18_theme_toggle)

        # Compact corner-dock launch button right in titlebar
        dock_btn = _button(
            "",
            role="ghost",
            icon_name="pip",
            name="TitleWinBtn",
            theme=theme,
            clicked=window.return_to_work,
        )
        dock_btn.setProperty("icon_px", 14)
        dock_btn.setFixedSize(28, 26)
        dock_btn.setToolTip("切到右下角迷你悬浮伴侣")
        dock_btn.setAccessibleName("切到迷你悬浮伴侣")
        _apply_button_icon(dock_btn, theme)
        window.e18_title_dock = dock_btn
        row.addWidget(dock_btn)

        # Native-feeling frameless window controls
        min_btn = _button("", role="ghost", icon_name="minimize", name="TitleWinBtn", theme=theme,
                          clicked=window.showMinimized)
        min_btn.setProperty("icon_px", 13)
        min_btn.setFixedSize(28, 26)
        min_btn.setToolTip("最小化")
        _apply_button_icon(min_btn, theme)
        row.addWidget(min_btn)

        max_btn = _button("", role="ghost", icon_name="maximize", name="TitleWinBtn", theme=theme,
                          clicked=self._toggle_max)
        max_btn.setProperty("icon_px", 13)
        max_btn.setFixedSize(28, 26)
        max_btn.setToolTip("最大化")
        _apply_button_icon(max_btn, theme)
        window.e18_max_btn = max_btn
        row.addWidget(max_btn)

        close_btn = _button("", role="ghost", icon_name="x", name="TitleCloseBtn", theme=theme,
                            clicked=window.close)
        close_btn.setProperty("icon_px", 13)
        close_btn.setFixedSize(28, 26)
        close_btn.setToolTip("关闭")
        _apply_button_icon(close_btn, theme)
        row.addWidget(close_btn)

    def _toggle_max(self):
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_max()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._win.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_offset = event.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._win.isMaximized():
                self._win.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)


def _pulse_card(frame):
    if frame is None:
        return
    frame.setProperty("pulse", True)
    _repolish(frame)
    QTimer.singleShot(650, lambda f=frame: _clear_pulse(f))


def _clear_pulse(frame):
    try:
        frame.setProperty("pulse", False)
        _repolish(frame)
    except RuntimeError:
        pass


def apply_theme(window, theme="light"):
    """Switch main window, dialogs, floating companion, and icons smoothly."""
    theme = "dark" if theme == "dark" else "light"
    window._ui_theme = theme
    window.setStyleSheet(build_stylesheet(theme))
    apply_widget_style(window, theme)
    window.setWindowIcon(brand_app_icon(theme))
    for glyph in window.findChildren(BrandGlyph):
        glyph.set_theme(theme)
    for btn in window.findChildren(QPushButton):
        if btn.property("icon_name"):
            _apply_button_icon(btn, theme)
    for icon_lbl in window.findChildren(QLabel):
        ic_name = icon_lbl.property("card_icon_name")
        if ic_name:
            t_cur = tokens(theme)
            col = t_cur["accent"] if icon_lbl.property("card_icon_accent") else t_cur["ink_secondary"]
            icon_lbl.setPixmap(ds_icon(ic_name, col, 16).pixmap(16, 16))
    theme_btn = getattr(window, "e18_theme_toggle", None)
    if theme_btn is not None:
        theme_btn.setText("")
        theme_btn.setToolTip("切换为浅色暖白主题" if theme == "dark" else "切换为深色炭黑主题")
        theme_btn.setProperty("icon_name", "sun" if theme == "dark" else "moon")
        _apply_button_icon(theme_btn, theme)
    floating = getattr(window, "_floating", None)
    if floating is not None and hasattr(floating, "apply_theme"):
        floating.apply_theme(theme)
    chat = getattr(window, "_chat", None)
    if chat is not None and hasattr(chat, "apply_theme"):
        chat.apply_theme(theme)
    settings = getattr(window, "_settings", None)
    if settings is not None and hasattr(settings, "apply_theme"):
        settings.apply_theme(theme)
    telemetry_page = getattr(window, "telemetry_page", None)
    if telemetry_page is not None and hasattr(telemetry_page, "apply_theme"):
        telemetry_page.apply_theme(theme)


def toggle_theme(window):
    current = getattr(window, "_ui_theme", "light")
    apply_theme(window, "dark" if current == "light" else "light")


def build_shell(window):
    old = window.centralWidget()
    window._ui_theme = getattr(window, "_ui_theme", "light")
    theme = window._ui_theme

    # Outer transparent wrapper giving soft frameless shadow breathing space
    root = QWidget()
    root.setObjectName("E18Root")
    root.setStyleSheet("QWidget#E18Root { background: transparent; }")
    outer = QVBoxLayout(root)
    outer.setContentsMargins(5, 5, 5, 5)
    outer.setSpacing(0)

    # Rounded frameless window frame
    frame = QFrame()
    frame.setObjectName("E18WindowFrame")
    window.e18_window_frame = frame
    frame_layout = QVBoxLayout(frame)
    frame_layout.setContentsMargins(0, 0, 0, 0)
    frame_layout.setSpacing(0)

    titlebar = _TitleBar(window, theme)
    window.e18_titlebar = titlebar
    frame_layout.addWidget(titlebar)

    body = QWidget()
    body_row = QHBoxLayout(body)
    body_row.setContentsMargins(0, 0, 0, 0)
    body_row.setSpacing(0)

    sidebar = _build_sidebar(window)
    window.e18_sidebar = sidebar
    body_row.addWidget(sidebar)
    stage, bottombar = _build_stage(window)
    body_row.addWidget(stage, 1)
    frame_layout.addWidget(body, 1)

    outer.addWidget(frame, 1)
    window.setCentralWidget(root)

    watcher = _WindowChromeWatcher(window, sidebar, outer, frame, titlebar, bottombar)
    window._e18_resize_watcher = watcher
    window.setMouseTracking(True)
    window.installEventFilter(watcher)

    from .studio_pages import mount_studio_pages
    mount_studio_pages(window)

    apply_theme(window, window._ui_theme)
    if old is not None:
        old.deleteLater()
    refresh_shell(window)
    show_page(window, "new")


def _build_sidebar(window):
    theme = getattr(window, "_ui_theme", "light")
    sidebar = QFrame()
    sidebar.setObjectName("E18Sidebar")
    sidebar.setFixedWidth(166)
    layout = QVBoxLayout(sidebar)
    layout.setContentsMargins(8, 10, 8, 10)
    layout.setSpacing(3)

    nav_scroll = QScrollArea()
    nav_scroll.setWidgetResizable(True)
    nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
    nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    nav_scroll.setMinimumHeight(80)
    nav_scroll.setStyleSheet("background: transparent;")
    nav_holder = QWidget()
    nav_holder.setStyleSheet("background: transparent;")
    nav_layout = QVBoxLayout(nav_holder)
    nav_layout.setContentsMargins(0, 0, 0, 0)
    nav_layout.setSpacing(2)

    window.e18_nav = {}

    def add_nav(key, text, icon_name, target_layout=None):
        btn = _button(
            text,
            role="nav",
            icon_name=icon_name,
            theme=theme,
            clicked=lambda checked=False, page=key: show_page(window, page),
        )
        btn.setCheckable(False)
        window.e18_nav[key] = btn
        (target_layout or nav_layout).addWidget(btn)
        return btn

    # Minimal All-Desktop primary rail:
    # Top level shows ONLY: 首页 + 桌面指引
    # Specialized tools (表格核对 / 文档审阅 / 架构遥测) live inside collapsible "更多工具".
    add_nav("new", "首页", "sparkles")

    window.e18_universal_nav_box = QVBoxLayout()
    window.e18_universal_nav_box.setContentsMargins(0, 0, 0, 0)
    window.e18_universal_nav_box.setSpacing(2)
    nav_layout.addLayout(window.e18_universal_nav_box)

    # Collapsible "更多工具" drawer (collapsed by default so main sidebar stays ultra-clean)
    tools_wrap_widget = QWidget()
    tools_wrap = QVBoxLayout(tools_wrap_widget)
    tools_wrap.setContentsMargins(0, 6, 0, 0)
    tools_wrap.setSpacing(2)
    tools_wrap.addWidget(_divider())

    window._e18_tools_open = False
    tools_toggle = _button("更多工具", role="nav", icon_name="chevron_right", theme=theme)
    tools_toggle.setProperty("icon_px", 13)
    _apply_button_icon(tools_toggle, theme)
    window.e18_tools_toggle = tools_toggle
    tools_wrap.addWidget(tools_toggle)

    tools_items = QWidget()
    tools_items_layout = QVBoxLayout(tools_items)
    tools_items_layout.setContentsMargins(6, 0, 0, 0)
    tools_items_layout.setSpacing(1)
    add_nav("current", "表格核对", "table", tools_items_layout)

    window.e18_studio_nav_box = QVBoxLayout()
    window.e18_studio_nav_box.setContentsMargins(0, 0, 0, 0)
    window.e18_studio_nav_box.setSpacing(1)
    tools_items_layout.addLayout(window.e18_studio_nav_box)

    tools_items.setVisible(False)
    window.e18_tools_items = tools_items
    tools_wrap.addWidget(tools_items)

    def _animate_drawer(container, opened: bool, *, animate: bool = True):
        prev = getattr(container, "_slide_anim", None)
        if prev is not None:
            try:
                prev.stop()
                prev.deleteLater()
            except RuntimeError:
                pass
            container._slide_anim = None
        if not animate or not window.isVisible():
            container.setMaximumHeight(16777215 if opened else 0)
            container.setVisible(bool(opened))
            return
        if opened:
            container.setMaximumHeight(16777215)
            container.setVisible(True)
            target_h = max(1, container.sizeHint().height())
            container.setMaximumHeight(0)
            anim = QPropertyAnimation(container, b"maximumHeight", container)
            anim.setDuration(190)
            anim.setStartValue(0)
            anim.setEndValue(target_h)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _done_open():
                try:
                    container.setMaximumHeight(16777215)
                    container._slide_anim = None
                except RuntimeError:
                    pass

            anim.finished.connect(_done_open)
            container._slide_anim = anim
            anim.start()
        else:
            start_h = max(0, container.height())
            if start_h <= 0:
                container.setVisible(False)
                return
            anim = QPropertyAnimation(container, b"maximumHeight", container)
            anim.setDuration(170)
            anim.setStartValue(start_h)
            anim.setEndValue(0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _done_close():
                try:
                    container.setVisible(False)
                    container.setMaximumHeight(16777215)
                    container._slide_anim = None
                except RuntimeError:
                    pass

            anim.finished.connect(_done_close)
            container._slide_anim = anim
            anim.start()

    def set_tools_open(opened: bool, *, animate: bool = True):
        if bool(opened) == window._e18_tools_open and tools_items.isVisible() == bool(opened):
            return
        window._e18_tools_open = bool(opened)
        _animate_drawer(tools_items, window._e18_tools_open, animate=animate)
        tools_toggle.setProperty("icon_name", "chevron_down" if window._e18_tools_open else "chevron_right")
        _apply_button_icon(tools_toggle, getattr(window, "_ui_theme", "light"))

    window._e18_animate_drawer = _animate_drawer
    window._e18_set_tools_open = set_tools_open
    tools_toggle.clicked.connect(lambda: set_tools_open(not window._e18_tools_open, animate=True))
    nav_layout.addWidget(tools_wrap_widget)

    # Hidden legacy audit drawer handle (kept for programmatic nav / test compatibility;
    # redundant in sidebar because all tabs live cleanly inside 表格核对).
    window.e18_audit_box = QWidget()
    audit_wrap = QVBoxLayout(window.e18_audit_box)
    audit_wrap.setContentsMargins(0, 0, 0, 0)
    audit_wrap.setSpacing(2)

    window._e18_audit_open = False
    audit_toggle = _button("核查与权限", role="nav", icon_name="chevron_right", theme=theme)
    audit_toggle.setProperty("icon_px", 13)
    _apply_button_icon(audit_toggle, theme)
    window.e18_audit_toggle = audit_toggle
    audit_wrap.addWidget(audit_toggle)

    audit_items = QWidget()
    audit_items_layout = QVBoxLayout(audit_items)
    audit_items_layout.setContentsMargins(6, 0, 0, 0)
    audit_items_layout.setSpacing(1)
    add_nav("issues", "疑似问题", "alert", audit_items_layout)
    add_nav("review", "结果复核", "check_circle", audit_items_layout)
    add_nav("permissions", "权限与感知", "shield", audit_items_layout)
    audit_items.setVisible(False)
    window.e18_audit_items = audit_items
    audit_wrap.addWidget(audit_items)

    def toggle_audit():
        window._e18_audit_open = not window._e18_audit_open
        _animate_drawer(audit_items, window._e18_audit_open, animate=True)
        audit_toggle.setProperty("icon_name", "chevron_down" if window._e18_audit_open else "chevron_right")
        _apply_button_icon(audit_toggle, getattr(window, "_ui_theme", "light"))

    audit_toggle.clicked.connect(toggle_audit)
    window.e18_audit_box.setVisible(False)
    nav_layout.addWidget(window.e18_audit_box)

    nav_layout.addStretch(1)
    nav_scroll.setWidget(nav_holder)
    layout.addWidget(nav_scroll, 1)

    layout.addWidget(_divider())
    layout.addSpacing(3)

    # Compact bottom utilities (keeps history, chat, settings reachable with minimal footprint)
    window.e19_history_button.setProperty("role", "nav")
    window.e19_history_button.setProperty("icon_name", "clock")
    window.e19_history_button.setCursor(Qt.CursorShape.PointingHandCursor)
    window.e19_history_button.setText("历史")
    _apply_button_icon(window.e19_history_button, theme)
    window.e18_nav["history"] = window.e19_history_button

    window.chat_button.setProperty("role", "nav")
    window.chat_button.setProperty("icon_name", "message")
    window.chat_button.setCursor(Qt.CursorShape.PointingHandCursor)
    window.chat_button.setText("对话")
    _apply_button_icon(window.chat_button, theme)

    window.settings_button.setProperty("role", "nav")
    window.settings_button.setProperty("icon_name", "settings")
    window.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
    window.settings_button.setText("设置")
    _apply_button_icon(window.settings_button, theme)

    util_row = QHBoxLayout()
    util_row.setContentsMargins(0, 0, 0, 0)
    util_row.setSpacing(2)
    for btn in (window.e19_history_button, window.settings_button):
        btn.setMinimumWidth(0)
        util_row.addWidget(btn, 1)
    layout.addLayout(util_row)
    layout.addWidget(window.chat_button)
    window.chat_button.setVisible(False)

    # Titlebar already exposes the corner-dock icon button; keep floating_toggle wired but hidden to declutter sidebar
    window.floating_toggle.setText("角落伴侣")
    window.floating_toggle.setProperty("role", "ghost")
    window.floating_toggle.setProperty("icon_name", "pip")
    window.floating_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
    _apply_button_icon(window.floating_toggle, theme)
    window.floating_toggle.setVisible(False)
    layout.addWidget(window.floating_toggle)
    return sidebar


def _build_stage(window):
    stage = QWidget()
    stage.setObjectName("TaskStage")
    layout = QVBoxLayout(stage)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    top = QFrame()
    top.setObjectName("E18TopBar")
    window.safety_bar = top
    top_layout = QHBoxLayout(top)
    top_layout.setContentsMargins(16, 7, 16, 7)
    top_layout.setSpacing(8)
    top_layout.addWidget(_label("读取许可", name="E18SectionLabel"))
    window.e18_safety_excel = _label("Excel：未授予", chip=True, tone="muted")
    top_layout.addWidget(window.e18_safety_excel)
    top_layout.addStretch(1)
    for key, text, role in (("pause", "暂停", "ghost"), ("resume", "恢复", "soft"), ("revoke", "撤销读取", "danger")):
        btn = window.buttons[key]
        btn.setText(text)
        btn.setProperty("role", role)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        top_layout.addWidget(btn)
    layout.addWidget(top)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    window.content_scroll = scroll

    stack = SmoothPageStack(duration=180, slide_axis="y", slide_px=8)
    stack.setObjectName("TaskPages")
    stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    window.e18_stack = stack
    stack.addWidget(_build_new_page(window))       # index 0
    stack.addWidget(_build_current_page(window))   # index 1
    stack.addWidget(_build_history_page(window))   # index 2
    stack.addWidget(_build_empty_page(window))     # index 3
    scroll.setWidget(stack)
    layout.addWidget(scroll, 1)

    bottom = QFrame()
    bottom.setObjectName("E18BottomBar")
    bottom_layout = QVBoxLayout(bottom)
    bottom_layout.setContentsMargins(16, 5, 16, 6)
    bottom_layout.setSpacing(4)
    window.error_panel.setObjectName("E18ErrorPanel")
    window.error_panel.setMaximumHeight(88)
    bottom_layout.addWidget(window.error_panel)
    bottom_layout.addWidget(window.invitation)
    window.status.setObjectName("E18Muted")
    bottom_layout.addWidget(window.status)
    layout.addWidget(bottom)
    return stage, bottom


def _build_empty_page(window):
    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(24, 56, 24, 40)
    outer.addStretch(1)

    card = QFrame()
    card.setObjectName("E18EmptyCard")
    card.setMaximumWidth(420)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(28, 28, 28, 26)
    card_layout.setSpacing(10)
    glyph = BrandGlyph(40, getattr(window, "_ui_theme", "light"))
    card_layout.addWidget(glyph, 0, Qt.AlignmentFlag.AlignCenter)
    title = _label("尚未绑定表格核对任务", name="E18TaskTitle")
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    card_layout.addWidget(title)
    sub = _label(
        "表格核对用于直读 Excel / WPS 表格底层公式与账目复算；"
        "如需引导任意其他桌面软件，可直接打开「桌面指引」或切到右下角伴侣。",
        muted=True,
        wrap=True,
    )
    sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
    card_layout.addWidget(sub)
    card_layout.addSpacing(6)
    cta_row = QHBoxLayout()
    cta_row.setSpacing(8)
    cta_row.addStretch(1)
    cta = _button("去首页新建", role="primary", icon_name="plus",
                  theme=getattr(window, "_ui_theme", "light"),
                  clicked=lambda: show_page(window, "new"))
    cta_guide = _button("打开桌面指引", role="soft", icon_name="compass",
                        theme=getattr(window, "_ui_theme", "light"),
                        clicked=lambda: show_page(window, "universal"))
    cta_row.addWidget(cta)
    cta_row.addWidget(cta_guide)
    cta_row.addStretch(1)
    card_layout.addLayout(cta_row)

    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(card)
    row.addStretch(1)
    outer.addLayout(row)
    outer.addStretch(2)
    return page


def _build_new_page(window):
    theme = getattr(window, "_ui_theme", "light")
    page = QWidget()
    page.setObjectName("TaskNewPage")
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(24, 30, 24, 28)
    page_layout.setSpacing(0)
    page_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    content = QWidget()
    content.setMaximumWidth(660)
    content_layout = QVBoxLayout(content)
    content_layout.setContentsMargins(0, 0, 0, 0)
    content_layout.setSpacing(0)

    stack = SmoothPageStack(duration=170, slide_axis="x", slide_px=14)
    stack.setObjectName("TaskDraftSteps")
    window.e18_new_stack = stack
    content_layout.addWidget(stack, 1)

    # Step 0: Ultra-Clean Zen All-Desktop Launcher (zero redundant cards/buttons)
    composer = QWidget()
    window.e18_composer = composer
    composer_layout = QVBoxLayout(composer)
    composer_layout.setContentsMargins(4, 42, 4, 16)
    composer_layout.setSpacing(0)

    hero_glyph = BrandGlyph(50, theme)
    composer_layout.addWidget(hero_glyph, 0, Qt.AlignmentFlag.AlignCenter)
    composer_layout.addSpacing(14)

    title = _label("今天想一起完成什么？", name="E18HeroTitle")
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    composer_layout.addWidget(title)
    composer_layout.addSpacing(6)

    subtitle = _label("全桌面 AI 工作伴侣", name="HomeHeroSubtitle")
    subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
    composer_layout.addWidget(subtitle)
    composer_layout.addSpacing(24)

    # Reserved layout handles for backwards compatibility
    window.e18_mode_strip = QHBoxLayout()
    window.e18_mode_strip.setSpacing(0)
    window.e18_mode_strip.setContentsMargins(0, 0, 0, 0)
    composer_layout.addLayout(window.e18_mode_strip)

    composer_card = QFrame()
    composer_card.setObjectName("TaskComposer")
    composer_card_layout = QVBoxLayout(composer_card)
    composer_card_layout.setContentsMargins(18, 16, 18, 14)
    composer_card_layout.setSpacing(10)

    window.e18_goal = window.fields["goal"]
    window.e18_goal.setObjectName("E18GoalInput")
    window.e18_goal.setPlaceholderText(
        "一句话告诉我你的目标，例如：核对 Excel 销售表公式、在 Word/WPS 导出 PDF、或审阅文档…"
    )
    window.e18_goal.setAccessibleName("任务目标")
    window.e18_goal.setFixedHeight(112)
    focus_watcher = _ComposerFocusWatcher(composer_card, composer_card)
    window.e18_goal.installEventFilter(focus_watcher)
    composer_card_layout.addWidget(window.e18_goal)

    composer_card_layout.addWidget(_divider())

    chips = QHBoxLayout()
    chips.setSpacing(6)
    for value in ("核对 Excel 销售表合计与公式", "在 Word / WPS 导出 PDF", "审阅季度报告缺漏"):
        chip = _button(value, role="example", theme=theme)
        chip.clicked.connect(lambda checked=False, text=value: window.e18_goal.setText(text))
        chips.addWidget(chip)
    chips.addStretch(1)
    composer_card_layout.addLayout(chips)

    composer_actions = QHBoxLayout()
    composer_actions.setSpacing(8)
    window.e18_direct_start = _button(
        "直接开始工作",
        role="soft",
        icon_name="compass",
        theme=theme,
        clicked=lambda: window.start_zero_input_work(),
    )
    window.e18_direct_start.setToolTip("免输入任务：收起大窗口到右下角，由 FollowMe 自动识别当前软件并提供提示与引导")
    composer_actions.addWidget(window.e18_direct_start)
    composer_actions.addStretch(1)
    window.e18_create = _button("创建任务", role="primary", clicked=lambda: continue_to_details(window), theme=theme)
    composer_actions.addWidget(window.e18_create)
    composer_card_layout.addLayout(composer_actions)
    composer_layout.addWidget(composer_card)
    composer_layout.addStretch(1)
    stack.addWidget(composer)

    # Step 1: Workbook selection & explicit per-capability consent (concise & clear)
    step1 = QWidget()
    step1_layout = QVBoxLayout(step1)
    step1_layout.setContentsMargins(0, 12, 0, 0)
    step1_layout.setSpacing(12)

    stepper = QHBoxLayout()
    stepper.setSpacing(8)
    stepper.addWidget(_label("步骤 2 / 2", name="E18StepBadge"))
    stepper.addWidget(_label("确认工作簿与读取授权后，自动切入角落伴侣", muted=True))
    stepper.addStretch(1)
    step1_layout.addLayout(stepper)

    card = _card()
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(22, 20, 22, 20)
    card_layout.setSpacing(14)
    card_layout.addWidget(_label("选择工作簿并授权", name="E18TaskTitle"))

    quote = QFrame()
    quote.setObjectName("E18GoalQuote")
    quote_layout = QVBoxLayout(quote)
    quote_layout.setContentsMargins(12, 9, 12, 9)
    quote_layout.setSpacing(2)
    quote_layout.addWidget(_label("任务目标", name="E18SectionLabel"))
    window.e18_intent_summary = _label("", wrap=True)
    quote_layout.addWidget(window.e18_intent_summary)
    card_layout.addWidget(quote)

    workbook = QFrame()
    workbook.setObjectName("E18InsetCard")
    workbook_layout = QVBoxLayout(workbook)
    workbook_layout.setContentsMargins(14, 12, 14, 12)
    workbook_layout.setSpacing(6)
    workbook_layout.addWidget(_label("目标工作簿", name="E18CardTitle"))
    workbook_row = QHBoxLayout()
    workbook_row.setSpacing(8)
    workbook_row.addWidget(window.e19_workbook_label, 1)
    window.e19_pick.setProperty("role", "ghost")
    window.e19_pick.setProperty("icon_name", "table")
    window.e19_pick.setCursor(Qt.CursorShape.PointingHandCursor)
    _apply_button_icon(window.e19_pick, theme)
    workbook_row.addWidget(window.e19_pick)
    workbook_layout.addLayout(workbook_row)
    card_layout.addWidget(workbook)

    consent = QFrame()
    consent.setObjectName("E18InsetCard")
    consent_layout = QVBoxLayout(consent)
    consent_layout.setContentsMargins(14, 12, 14, 12)
    consent_layout.setSpacing(8)
    consent_layout.addWidget(_label("授权范围", name="E18CardTitle"))
    window.e19_observe_consent.setText("允许读取选定的 Excel 工作簿（不修改原表）")
    window.e19_cloud_consent.setText("允许向云端 AI 发送任务必要内容（可选）")
    consent_layout.addWidget(window.e19_observe_consent)
    consent_layout.addWidget(window.e19_cloud_consent)
    card_layout.addWidget(consent)

    footer = QHBoxLayout()
    footer.setSpacing(8)
    footer.addWidget(_button("返回", role="ghost", clicked=lambda: stack.setCurrentIndex(0), theme=theme))
    advanced = _button("高级范围", role="link", clicked=lambda: show_scope_details(window), theme=theme)
    footer.addWidget(advanced)
    footer.addStretch(1)
    window.e19_begin.setProperty("role", "primary")
    window.e19_begin.setCursor(Qt.CursorShape.PointingHandCursor)
    footer.addWidget(window.e19_begin)
    card_layout.addLayout(footer)
    step1_layout.addWidget(card)
    step1_layout.addStretch(1)
    stack.addWidget(step1)

    # Step 2: Explicit advanced task detail & scope
    step2 = QWidget()
    step2_layout = QVBoxLayout(step2)
    step2_layout.setContentsMargins(0, 6, 0, 0)
    step2_layout.setSpacing(10)
    detail = _card()
    window.form_widget = detail
    detail_layout = QVBoxLayout(detail)
    detail_layout.setContentsMargins(20, 18, 20, 18)
    detail_layout.setSpacing(10)
    window.e18_goal_summary = _label("目标：尚未填写", name="E18CardTitle", wrap=True)
    detail_layout.addWidget(window.e18_goal_summary)
    detail_layout.addWidget(_label("高级范围（可选）", name="E18SectionLabel"))

    form = QWidget()
    grid = QGridLayout(form)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(8)
    rows = (("requirements", "任务要求"), ("expected", "预期结果"),
            ("sheet", "工作表"), ("area", "允许读取范围"), ("result", "结果位置"))
    for row_idx, (key, text) in enumerate(rows):
        grid.addWidget(_label(text, name="E18FieldLabel"), row_idx, 0)
        entry = window.fields[key]
        entry.setAccessibleName(text)
        entry.setMinimumHeight(32)
        grid.addWidget(entry, row_idx, 1)
    grid.addWidget(_label("工作簿路径", name="E18FieldLabel"), len(rows), 0)
    wb_row = QHBoxLayout()
    wb_row.setSpacing(6)
    window.fields["workbook"].setAccessibleName("工作簿完整路径")
    window.fields["workbook"].setMinimumHeight(32)
    wb_row.addWidget(window.fields["workbook"], 1)
    wb_row.addWidget(_button("选择文件", role="ghost", clicked=window._pick, theme=theme))
    grid.addLayout(wb_row, len(rows), 1)
    grid.setColumnStretch(1, 1)
    detail_layout.addWidget(form)
    detail_layout.addWidget(window.persist)
    detail_layout.addWidget(window.preview)
    action_row = QHBoxLayout()
    action_row.setSpacing(8)
    action_row.addWidget(_button("返回", role="link", clicked=lambda: stack.setCurrentIndex(1), theme=theme))
    action_row.addWidget(_button("示例", role="link", clicked=window._sample, theme=theme))
    action_row.addStretch(1)
    window.buttons["propose"].setProperty("role", "soft")
    window.buttons["confirm"].setProperty("role", "primary")
    action_row.addWidget(window.buttons["propose"])
    action_row.addWidget(window.buttons["confirm"])
    detail_layout.addLayout(action_row)
    step2_layout.addWidget(detail)
    step2_layout.addStretch(1)
    stack.addWidget(step2)

    # Switch task prompt
    switch = QWidget()
    switch_outer = QVBoxLayout(switch)
    switch_outer.setContentsMargins(0, 32, 0, 20)
    switch_card = QFrame()
    switch_card.setObjectName("E18EmptyCard")
    switch_card.setMaximumWidth(460)
    sc_layout = QVBoxLayout(switch_card)
    sc_layout.setContentsMargins(28, 26, 28, 24)
    sc_layout.setSpacing(10)
    sc_layout.addWidget(_label("当前已有一个进行中的任务", name="E18TaskTitle"))
    sc_layout.addWidget(_label("新建任务会安全结束当前跟随并重新确认授权。", muted=True, wrap=True))
    sc_layout.addSpacing(8)
    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    btn_row.addWidget(_button("继续当前任务", role="ghost", clicked=lambda: show_page(window, "current"), theme=theme))
    btn_row.addStretch(1)
    btn_row.addWidget(_button("结束并新建", role="primary", clicked=lambda: window.end_session(), theme=theme))
    sc_layout.addLayout(btn_row)
    switch_center = QHBoxLayout()
    switch_center.addStretch(1)
    switch_center.addWidget(switch_card)
    switch_center.addStretch(1)
    switch_outer.addLayout(switch_center)
    switch_outer.addStretch(1)
    window.switch_task_page = switch
    stack.addWidget(switch)

    centered = QHBoxLayout()
    centered.addStretch(1)
    centered.addWidget(content, 20)
    centered.addStretch(1)
    page_layout.addLayout(centered)
    page_layout.addStretch(1)
    return page


def _build_history_page(window):
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)

    header = QHBoxLayout()
    header.addWidget(_label("任务记录", name="E18TaskTitle"))
    header.addStretch(1)
    window.e19_restore.setProperty("role", "soft")
    window.e19_restore.setCursor(Qt.CursorShape.PointingHandCursor)
    header.addWidget(window.e19_restore)
    layout.addLayout(header)

    card = _card()
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(14, 14, 14, 14)
    window.e19_history_view.setMaximumHeight(16777215)
    window.e19_history_view.setMinimumHeight(320)
    card_layout.addWidget(window.e19_history_view, 1)
    layout.addWidget(card, 1)
    return page


def _build_current_page(window):
    theme = getattr(window, "_ui_theme", "light")
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(10)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    # 1. Calm Hero Header
    header = QHBoxLayout()
    header.setSpacing(10)
    title_block = QVBoxLayout()
    title_block.setSpacing(2)
    window.e18_task_title = _label("尚未创建任务", name="E18TaskTitle", wrap=True)
    window.e18_task_meta = _label("来源：Excel（本地读取） · 确认前不读取", muted=True, wrap=True)
    title_block.addWidget(window.e18_task_title)
    title_block.addWidget(window.e18_task_meta)
    header.addLayout(title_block, 1)
    window.e18_status_pill = _label("待创建", name="E18StatusPill", tone="muted")
    window.e18_status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
    header.addWidget(window.e18_status_pill, 0, Qt.AlignmentFlag.AlignTop)
    layout.addLayout(header)

    # 2. Primary Focus Card (Hero action + compact status chips + collapsible diagnostics)
    next_card = _card(name="E18FocusCard")
    next_layout = QVBoxLayout(next_card)
    next_layout.setContentsMargins(14, 12, 14, 12)
    next_layout.setSpacing(9)

    chips_grid = QGridLayout()
    chips_grid.setHorizontalSpacing(6)
    chips_grid.setVerticalSpacing(4)
    window.e18_chip_excel = _label("Excel：未授予", chip=True, tone="muted")
    window.e18_chip_cloud = _label("云传输：未授权", chip=True, tone="muted")
    window.e18_chip_model = _label("模型：未配置", chip=True, tone="muted")
    window.e18_chip_round = _label("读取：0 轮", chip=True, tone="muted")
    for idx, chip in enumerate((window.e18_chip_excel, window.e18_chip_cloud, window.e18_chip_model, window.e18_chip_round)):
        chips_grid.addWidget(chip, idx // 2, idx % 2, Qt.AlignmentFlag.AlignLeft)
    chips_grid.setColumnStretch(2, 1)
    next_layout.addLayout(chips_grid)

    window.e18_next_title = _label("下一步：等待有效观测", name="E18CardTitle", wrap=True)
    window.e18_next_detail = _label("开始跟随后，可在这里或角落伴侣中查看提示与指引。", muted=True, wrap=True)
    next_layout.addWidget(window.e18_next_title)
    next_layout.addWidget(window.e18_next_detail)

    # Inline clarification reply bar (visible ONLY when AI returns needs_clarification=True)
    window.e18_clarify_box = QFrame()
    window.e18_clarify_box.setObjectName("E18InsetCard")
    clarify_row = QHBoxLayout(window.e18_clarify_box)
    clarify_row.setContentsMargins(10, 8, 10, 8)
    clarify_row.setSpacing(8)
    window.e18_clarify_input = ImeSafeLineEdit()
    window.e18_clarify_input.setMaxLength(1100)
    window.e18_clarify_input.setPlaceholderText("直接回复模型的问题（例如：重点核对销售额合计与毛利率公式）…")
    window.e18_clarify_input.setAccessibleName("回复模型澄清问题")
    window.e18_clarify_send = _button(
        "回复并继续",
        role="primary",
        theme=theme,
        clicked=lambda: window._submit_clarification(),
    )
    window.e18_clarify_input.returnPressed.connect(lambda: window._submit_clarification())
    window.e18_clarify_input.textChanged.connect(
        lambda: window.e18_clarify_send.setEnabled(
            window._can_analyze() and bool(window.e18_clarify_input.text().strip())
        )
    )
    clarify_row.addWidget(window.e18_clarify_input, 1)
    clarify_row.addWidget(window.e18_clarify_send)
    window.e18_clarify_box.setVisible(False)
    next_layout.addWidget(window.e18_clarify_box)

    # Primary 4-action grid (calm hierarchy: 角落伴侣, 指导当前小目标, AI 分析, 结束任务)
    primary_actions = QGridLayout()
    primary_actions.setHorizontalSpacing(6)
    primary_actions.setVerticalSpacing(6)
    window.e18_back_work = _button("进入角落伴侣", role="accent", icon_name="pip", theme=theme,
                                   clicked=window.return_to_work)
    window.buttons["guide_now"].setProperty("role", "primary")
    window.buttons["guide_now"].setProperty("icon_name", "crosshair")
    window.buttons["analyze"].setProperty("role", "soft")
    window.buttons["analyze"].setProperty("icon_name", "sparkles")
    window.end_session_button = _button("结束任务", role="ghost", theme=theme, clicked=lambda: window.end_session())
    for idx, btn in enumerate((window.e18_back_work, window.buttons["guide_now"],
                               window.buttons["analyze"], window.end_session_button)):
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        btn.setMinimumWidth(0)
        _apply_button_icon(btn, theme)
        primary_actions.addWidget(btn, idx // 2, idx % 2)
    next_layout.addLayout(primary_actions)

    # Contextual recovery / stop-guide controls (hidden unless needed)
    context_row = QHBoxLayout()
    context_row.setSpacing(6)
    window.e18_end_guide = _button("结束指导", role="ghost", theme=theme, clicked=window._end_guidance)
    window.reconnect = _button("重选工作簿", role="soft", icon_name="refresh", theme=theme,
                               clicked=lambda: window.end_session(True))
    window.buttons["end_guidance"].setProperty("role", "ghost")
    window.buttons["end_guidance"].setCursor(Qt.CursorShape.PointingHandCursor)
    window.e18_end_guide.setVisible(False)
    for btn in (window.buttons["end_guidance"], window.reconnect, window.e18_end_guide):
        btn.setMinimumWidth(0)
        context_row.addWidget(btn)
    context_row.addStretch(1)
    next_layout.addLayout(context_row)

    next_layout.addWidget(window.e19_quiet)

    # Collapsible observation & telemetry diagnostics (keeps hero card crisp by default)
    window._e18_details_open = False
    details_toggle = _button("查看观测明细与计数", role="link", icon_name="chevron_right", theme=theme)
    details_toggle.setProperty("icon_px", 12)
    _apply_button_icon(details_toggle, theme)
    window.e18_details_toggle = details_toggle
    next_layout.addWidget(details_toggle, 0, Qt.AlignmentFlag.AlignLeft)

    details_box = QWidget()
    details_layout = QVBoxLayout(details_box)
    details_layout.setContentsMargins(2, 2, 2, 2)
    details_layout.setSpacing(4)
    details_layout.addWidget(window.e19_understanding)
    details_layout.addWidget(window.e19_evidence)
    details_layout.addWidget(window.e19_usage)
    window.e18_progress = _label("", muted=True, wrap=True)
    details_layout.addWidget(window.e18_progress)
    details_box.setVisible(False)
    window.e18_details_box = details_box
    next_layout.addWidget(details_box)

    def set_details_open(opened: bool, *, animate: bool = True):
        opened = bool(opened)
        if opened == window._e18_details_open and details_box.isVisible() == opened:
            return
        window._e18_details_open = opened
        anim_fn = getattr(window, "_e18_animate_drawer", None)
        if callable(anim_fn):
            anim_fn(details_box, opened, animate=animate)
        else:
            details_box.setVisible(opened)
        details_toggle.setText("收起观测明细与计数" if opened else "查看观测明细与计数")
        details_toggle.setProperty("icon_name", "chevron_down" if opened else "chevron_right")
        _apply_button_icon(details_toggle, getattr(window, "_ui_theme", "light"))

    window._e18_set_details_open = set_details_open
    details_toggle.clicked.connect(lambda: set_details_open(not window._e18_details_open, animate=True))
    layout.addWidget(next_card)

    # 3. Live Observed Sheet Table Card (clean & compact)
    table_card = _card()
    table_layout = QVBoxLayout(table_card)
    table_layout.setContentsMargins(14, 10, 14, 10)
    table_layout.setSpacing(7)
    table_layout.addWidget(_label("当前观测单元格", name="E18CardTitle"))
    table_tools = QGridLayout()
    table_tools.setHorizontalSpacing(6)
    table_tools.setVerticalSpacing(6)
    window.buttons["read"].setProperty("role", "ghost")
    window.buttons["review_result"].setProperty("role", "soft")
    window.buttons["guide"].setProperty("role", "ghost")
    window.buttons["hide_guide"].setProperty("role", "ghost")
    for col, key in enumerate(("read", "review_result")):
        button = window.buttons[key]
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(0)
        table_tools.addWidget(button, 0, col)
    guide_row = QHBoxLayout()
    guide_row.setContentsMargins(0, 0, 0, 0)
    guide_row.setSpacing(6)
    for key in ("guide", "hide_guide"):
        button = window.buttons[key]
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(0)
        if key == "hide_guide":
            button.setVisible(False)
        guide_row.addWidget(button, 1)
    table_tools.addLayout(guide_row, 1, 0, 1, 2)
    table_layout.addLayout(table_tools)
    window.observation_range_read.setProperty("role", "soft")
    window.observation_range_reset.setProperty("role", "ghost")
    window.previous_page.setProperty("role", "ghost")
    window.next_page.setProperty("role", "ghost")
    table_layout.addWidget(window.observation_range_controls)
    table_layout.addWidget(window.observation_pager)
    window.table.setMinimumHeight(180)
    window.table.setAlternatingRowColors(True)
    window.table.verticalHeader().setDefaultSectionSize(27)
    window.table.verticalHeader().setVisible(False)
    mono = QFont("Cascadia Mono", 10)
    mono.setStyleHint(QFont.StyleHint.Monospace)
    window.table.setFont(mono)
    table_layout.addWidget(window.table, 1)
    layout.addWidget(table_card)

    # 4. Tabbed Analysis Inspector (smooth tab transitions; never hijacked by auto-poll)
    window.analysis_tabs.setMinimumHeight(260)
    window.analysis_tabs.setMinimumWidth(0)
    window.analysis_tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    attach_smooth_tab_transition(window.analysis_tabs, duration=150, slide_px=4)
    for key in ("issue_evidence", "issue_guide", "issue_ignore", "issue_objection"):
        window.buttons[key].setProperty("role", "soft" if key in ("issue_evidence", "issue_guide") else "ghost")
        window.buttons[key].setCursor(Qt.CursorShape.PointingHandCursor)
        window.buttons[key].setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        window.buttons[key].setMinimumWidth(0)
    layout.addWidget(window.analysis_tabs)

    # 5. Compact Secondary Tools, Cloud Consent & Task Completion Footer
    auth = _card()
    window.e18_permissions = auth
    auth_layout = QVBoxLayout(auth)
    auth_layout.setContentsMargins(14, 10, 14, 10)
    auth_layout.setSpacing(7)
    auth_layout.addWidget(_label("进阶核对与云端授权", name="E18SectionLabel"))

    secondary_grid = QGridLayout()
    secondary_grid.setHorizontalSpacing(6)
    secondary_grid.setVerticalSpacing(6)
    for idx, (key, role) in enumerate((("hint", "ghost"), ("next_step", "ghost"),
                                       ("reconcile_orders", "soft"), ("objection", "ghost"))):
        button = window.buttons[key]
        button.setProperty("role", role)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(0)
        secondary_grid.addWidget(button, idx // 2, idx % 2)
    auth_layout.addLayout(secondary_grid)

    window.cloud_consent.setText("同意云传输（不会自动授权）")
    window.cloud_consent.setToolTip(
        "发送范围：任务文字、获准格的地址、值、公式；提问还发送问题和同一观测下最多3轮历史。")
    auth_layout.addWidget(window.cloud_consent)

    cloud_grid = QGridLayout()
    cloud_grid.setHorizontalSpacing(6)
    cloud_grid.setVerticalSpacing(6)
    for idx, (key, role) in enumerate((("grant_cloud", "primary"), ("revoke_cloud", "danger"))):
        button = window.buttons[key]
        button.setProperty("role", role)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(0)
        cloud_grid.addWidget(button, 0, idx)
    auth_layout.addLayout(cloud_grid)

    done_row = QHBoxLayout()
    done_row.setSpacing(6)
    window.e19_goal_done.setMinimumWidth(0)
    done_row.addWidget(window.e19_goal_done)
    window.e19_finish.setProperty("role", "ghost")
    window.e19_finish.setMinimumWidth(0)
    window.e19_finish.setCursor(Qt.CursorShape.PointingHandCursor)
    done_row.addWidget(window.e19_finish)
    done_row.addStretch(1)
    auth_layout.addLayout(done_row)
    layout.addWidget(auth)
    return page


def refresh_shell(window):
    state = getattr(window, "_state", {}) or {}
    active = state.get("active") or state.get("draft") or {}
    goal = str(active.get("goal") or "").strip()
    name = state.get("state", "NO_TASK")
    task_id = state.get("task_id")
    task_title = goal or ("新建任务：描述你要完成的 Excel 任务" if not task_id else "尚未命名任务")
    window.e18_task_title.setText(task_title[:100])
    workbook = str(active.get("workbook") or "")
    meta = "来源：Excel（本地读取）"
    if workbook:
        meta += " · " + Path(workbook).name
    if active.get("sheet") and active.get("range"):
        meta += f" · {active.get('sheet')}!{active.get('range')}"
    if active.get("result"):
        meta += f" · 结果 {active.get('result')}"
    if not task_id:
        meta += " · 确认前不读取"
    window.e18_task_meta.setText(meta)

    status_names = {"NO_TASK": "待创建", "AWAITING_CONFIRMATION": "待确认",
                    "ACTIVE": "进行中", "PAUSED": "暂停", "REVOKED": "读取已撤销",
                    "FAULTED": "故障"}
    label = status_names.get(name, str(name or "待创建"))
    tone = {"ACTIVE": "ok", "AWAITING_CONFIRMATION": "warn", "PAUSED": "warn",
            "REVOKED": "muted", "FAULTED": "bad"}.get(name, "muted")
    window.e18_status_pill.setText(label)
    window.e18_status_pill.setProperty("tone", tone)
    _repolish(window.e18_status_pill)

    title_status = getattr(window, "e18_title_status", None)
    if title_status is not None:
        title_status.setText(f"· {label}" if task_id else "")

    excel = bool(state.get("excel_allowed"))
    cloud = bool(state.get("cloud_allowed"))
    raw_ms = state.get("model_status")
    ms_code = raw_ms.get("state") if isinstance(raw_ms, dict) else raw_ms
    if not isinstance(ms_code, str):
        ms_code = None
    model = {"NOT_CONNECTED": "未配置", "CONFIGURED_UNVERIFIED": "已配置，未验证",
             "CONNECTED": "已成功调用", "CONFIG_ERROR": "配置无效",
             "TEST_TRANSPORT": "离线测试", "SIMULATED_OFFLINE": "离线模拟"}.get(ms_code, "未知")
    rounds = state.get("collection", 0) or 0
    model_tone = ("warn" if ms_code == "SIMULATED_OFFLINE"
                  else "ok" if ms_code == "CONNECTED" else "muted")
    for chip, text, tone_value in (
            (window.e18_chip_excel, f"Excel：{'已授予' if excel else '未授予'}", "ok" if excel else "muted"),
            (window.e18_chip_cloud, f"云传输：{'已授权' if cloud else '未授权'}", "ok" if cloud else "muted"),
            (window.e18_chip_model, f"模型：{model}", model_tone),
            (window.e18_chip_round, f"读取：{rounds} 轮", "ok" if rounds else "muted")):
        chip.setText(text)
        chip.setProperty("tone", tone_value)
        _repolish(chip)
    window.e18_safety_excel.setText(f"Excel：{'已授予' if excel else '未授予'}")
    window.e18_safety_excel.setProperty("tone", "ok" if excel else "muted")
    _repolish(window.e18_safety_excel)

    if active:
        progress = f"目标：{goal[:80] or '未填写'} · 读取轮次：{rounds}"
        if active.get("range"):
            progress += f" · 范围：{active.get('sheet')}!{active.get('range')}"
    else:
        progress = "尚未创建任务；确认前不读取、不授权、不发送。"
    window.e18_progress.setText(progress)

    advice = getattr(window, "_advice", None)
    step = getattr(window, "_advice_step", -1)
    guidance = getattr(window, "_guidance", None)
    if guidance is not None and guidance.active:
        current = guidance.current()
        if current is not None:
            window.e18_next_title.setText("指导中：" + current.target.label)
            window.e18_next_detail.setText(current.text + "\n实际操作后自动更新；可随时结束指导。")
        else:
            window.e18_next_title.setText("指导已结束")
            window.e18_next_detail.setText("继续安静观察；任务、权限与错误监测保持不变。")
    elif getattr(window, "_understanding_failure", None):
        window.e18_next_title.setText("目标尚未理解，AI 协作暂停")
        failure_text = getattr(window, "_understanding_failure_text", None)
        reason = failure_text() if callable(failure_text) else "目标尚未理解。"
        window.e18_next_detail.setText(
            reason + "\n本地观察、权限与错误监测继续；不会自动重试，也不会用关键词模板补齐。"
            "\n需要重新理解时，请修改目标后重新开始任务；旧结果不会被当作已理解。")
    elif window._local_error_target():
        address = window._local_error_target()
        error = window._observation_cells[address].get("error_text") or "公式错误"
        window.e18_next_title.setText(f"检查 {address} · {error}")
        window.e18_next_detail.setText("点击“指导下一步”查看单元格位置，修改后会自动复查。")
    elif window._showing_hint and window._can_use_advice():
        window.e18_next_title.setText("当前提示")
        window.e18_next_detail.setText(window.ai_panel.toPlainText())
    elif advice and advice.get("steps"):
        steps = advice["steps"]
        next_index = step + 1
        if 0 <= next_index < len(steps):
            item = steps[next_index]
            target = item.get("target_address") or item.get("target_name") or "待定位"
            window.e18_next_title.setText(f"下一步：{target}")
            detail = item.get("text", "")
            if item.get("done_when"):
                detail += f"\n完成后重新观察：{item['done_when']}"
            window.e18_next_detail.setText(detail)
        else:
            window.e18_next_title.setText("当前建议已到最后一步")
            window.e18_next_detail.setText(
                "建议步骤已展示完；是否完成仍需用户对照任务要求确认，系统不自动判定，也不会写 Excel。")
    elif advice and advice.get("needs_clarification"):
        window.e18_next_title.setText("模型需要澄清")
        window.e18_next_detail.setText(str(advice.get("question") or "请补充任务信息。"))
    else:
        window.e18_next_title.setText("等待重新读取工作簿" if window._read_failures else
                                      "正在跟随当前工作簿" if name == "ACTIVE" else label)
        window.e18_next_detail.setText(
            window.chat_status() if not window._can_analyze() else "点击“分析表格，获取建议”查看下一步。")

    if hasattr(window, "e18_clarify_box"):
        show_clarify = bool(advice and advice.get("needs_clarification") and window._can_use_advice())
        window.e18_clarify_box.setVisible(show_clarify)
        if show_clarify:
            window.e18_clarify_input.setEnabled(not getattr(window, "_busy", False) and not getattr(window, "_closing", False))
            window.e18_clarify_send.setEnabled(
                window._can_analyze() and bool(window.e18_clarify_input.text().strip())
            )

    issues = getattr(window, "_issues", []) or []
    if getattr(window, "_understanding_failure", None):
        window.e18_nav["issues"].setText("疑似问题 · —（AI 未分析）")
    else:
        window.e18_nav["issues"].setText(f"疑似问题 · {len(issues)}" if issues else "疑似问题")
    enabled = not getattr(window, "_busy", False) and not getattr(window, "_closing", False)
    window.e18_composer.setEnabled(enabled and not task_id)
    window.safety_bar.setVisible(bool(task_id))
    if hasattr(window, "e18_audit_box"):
        window.e18_audit_box.setVisible(False)
    window.chat_button.setVisible(bool(task_id))
    window.reconnect.setVisible(bool(task_id) and (name in ("REVOKED", "FAULTED")
                               or window._read_failures > 0 or bool(window._understanding_failure)))
    window.end_session_button.setVisible(bool(task_id))
    window.end_session_button.setEnabled(not window._closing)
    guide_active = bool((guidance is not None and guidance.active) or getattr(window, "_l2_overlay_active", False))
    visual_guide = getattr(window, "guide", None)
    visual_active = bool(guide_active or (visual_guide is not None and getattr(visual_guide, "active", False)))
    if getattr(window, "_state", {}).get("task_id"):
        window.e18_back_work.setEnabled(enabled)
        window.e18_end_guide.setEnabled(window.buttons["end_guidance"].isEnabled())
    else:
        window.e18_back_work.setEnabled(False)
        window.e18_end_guide.setEnabled(False)
    window.e18_end_guide.setVisible(False)
    if "hide_guide" in window.buttons:
        window.buttons["hide_guide"].setVisible(visual_active)
    if hasattr(window, "e18_goal_summary"):
        window.e18_goal_summary.setText(f"目标：{goal[:120] or '尚未填写'}")
    if hasattr(window, "e19_understanding"):
        started = bool(task_id)
        window.e19_understanding.setVisible(started)
        window.e19_evidence.setVisible(started)
        window.e19_usage.setVisible(started)
        window.e19_quiet.setVisible(bool(window.e19_quiet.text()))
        window.e19_goal_done.setVisible(started)
        window.e19_finish.setVisible(started)
        window.buttons["end_guidance"].setVisible(guide_active)
        if hasattr(window, "e18_details_toggle"):
            window.e18_details_toggle.setVisible(started)
        if started and getattr(window, "_understanding_failure", None):
            opener = getattr(window, "_e18_set_details_open", None)
            if callable(opener):
                opener(True, animate=False)
        elif not started:
            opener = getattr(window, "_e18_set_details_open", None)
            if callable(opener):
                opener(False, animate=False)


def _scroll_to_child(window, widget, *, duration=110):
    window.content_scroll.ensureWidgetVisible(widget)
    target = window.content_scroll.verticalScrollBar().value()
    if target > 0 and window.isVisible() and duration > 0:
        current = getattr(window, "_last_scroll_val", 0)
        if abs(target - current) > 20:
            window.content_scroll.verticalScrollBar().setValue(current)
            smooth_scroll_to(window.content_scroll, target, duration=duration)


def show_page(window, name):
    window._last_scroll_val = window.content_scroll.verticalScrollBar().value()
    extra_pages = getattr(window, "_e18_extra_pages", {})
    if name in extra_pages:
        window.e18_stack.setCurrentWidget(extra_pages[name])
        smooth_scroll_to(window.content_scroll, 0, duration=0)
    else:
        if name in ("issues", "review", "permissions") and not window._state.get("task_id"):
            if name == "permissions":
                window.e18_stack.setCurrentIndex(0)
                continue_to_details(window, force_excel=True)
            name = "new"
        if name == "new":
            if window._state.get("task_id"):
                window.e18_new_stack.setCurrentWidget(window.switch_task_page)
            elif window.e18_new_stack.currentWidget() is window.switch_task_page:
                window.e18_new_stack.setCurrentIndex(0)
            window.e18_stack.setCurrentIndex(0)
            window.content_scroll.verticalScrollBar().setValue(0)
        elif name == "current" and not window._state.get("task_id"):
            window.e18_stack.setCurrentIndex(3)
            window.content_scroll.verticalScrollBar().setValue(0)
        elif name == "history":
            window.e18_stack.setCurrentIndex(2)
            window.content_scroll.verticalScrollBar().setValue(0)
        else:
            window.e18_stack.setCurrentIndex(1)
            if name == "issues":
                window.analysis_tabs.setCurrentWidget(window.issues_page)
                if not window.issues_panel.toPlainText():
                    window.issues_panel.setPlainText("没有当前有效分析结果；疑似问题卡片不可用。")
            elif name == "review":
                window.analysis_tabs.setCurrentWidget(window.review_panel)
                if not window.review_panel.toPlainText():
                    window.review_panel.setPlainText(
                        "尚未执行本地结果盘点。读取当前已授权范围后，点击“复核当前结果（本地）”。")
            if name in ("issues", "review"):
                _scroll_to_child(window, window.analysis_tabs, duration=110)
            elif name == "permissions":
                _scroll_to_child(window, window.e18_permissions, duration=110)
                _pulse_card(window.e18_permissions)
            elif name == "current":
                smooth_scroll_to(window.content_scroll, 0, duration=0)

    if name in ("current", "document", "telemetry", "issues", "review", "permissions"):
        opener = getattr(window, "_e18_set_tools_open", None)
        if callable(opener):
            opener(True)
    theme = getattr(window, "_ui_theme", "light")
    for key, button in getattr(window, "e18_nav", {}).items():
        button.setProperty("active", key == name)
        _repolish(button)
        _apply_button_icon(button, theme)
    window.e18_nav["current"].setProperty("active", name == "current")
    _repolish(window.e18_nav["current"])
    _apply_button_icon(window.e18_nav["current"], theme)


_SPREADSHEET_INTENT_KEYWORDS = (
    "表格", "工作簿", "工作表", "单元格", "公式", "合计", "求和", "对账",
    "明细", "开支", "销售", "账目", "退款", "金额", "核对",
    "excel", "xlsx", "xls", "sum", "#div", "#ref", "#value",
)
_DOCUMENT_INTENT_KEYWORDS = (
    "审阅", "文档", "报告", "论文", "排版", "大纲", "源码",
    "docx", "pptx", "markdown", ".py", ".md", "json", "批注", "错别字", "缺漏", "体检",
)
_DOCUMENT_CODE_REVIEW_KEYWORDS = (
    "审阅", "审查", "检查", "排查", "体检", "缺漏", "错误", "bug", "漏洞",
    "重构", "优化代码", "解释代码", "读懂代码", "代码质量",
)
_DESKTOP_APP_NAMES = (
    "vscode", "vs code", "pycharm", "idea", "wps", "word", "ppt", "powerpoint",
    "浏览器", "chrome", "edge", "firefox", "微信", "钉钉", "飞书", "系统设置",
)
_UI_CONFIG_ACTION_KEYWORDS = (
    "更换", "切换", "设置", "调整", "导出", "打开", "找到", "怎么", "如何",
    "在哪", "步骤", "插件", "扩展", "主题", "样式", "配色", "字体", "外观",
    "快捷键", "按钮", "菜单", "打印", "插入", "界面", "窗口", "可视化",
)
_UNIVERSAL_INTENT_KEYWORDS = (
    "导出", "pdf", "wps", "word", "vscode", "vs code", "pycharm", "浏览器",
    "chrome", "edge", "微信", "按钮", "菜单", "设置", "怎么点", "怎么", "如何",
    "在哪", "界面", "窗口", "目录", "打印", "快捷键", "软件", "网页", "表单",
    "填报", "切换", "指引", "操作", "主题", "样式", "配色", "字体", "外观",
    "插件", "扩展", "更换", "ppt", "powerpoint",
)


def detect_home_intent(goal: str) -> str:
    """Classify a free-text goal into universal desktop guide, spreadsheet audit, or document review."""
    text = str(goal or "").strip().lower()
    if not text:
        return "universal"
    if any(k in text for k in _SPREADSHEET_INTENT_KEYWORDS):
        return "excel"
    # Desktop software UI / settings guidance (e.g. "为我的vscode更换一个代码呈现样式", "在 WPS 文字导出 PDF")
    has_app = any(app in text for app in _DESKTOP_APP_NAMES)
    has_ui_action = any(verb in text for verb in _UI_CONFIG_ACTION_KEYWORDS)
    has_strong_doc = any(k in text for k in ("审阅", "错别字", "缺漏", "体检", "批注", "大纲", "论文", "排版"))
    if has_app and has_ui_action and not has_strong_doc:
        return "universal"
    if any(k in text for k in _DOCUMENT_INTENT_KEYWORDS):
        return "document"
    if "代码" in text:
        if any(k in text for k in _DOCUMENT_CODE_REVIEW_KEYWORDS) and not has_ui_action:
            return "document"
        if has_ui_action or has_app:
            return "universal"
        return "document"
    if any(k in text for k in _UNIVERSAL_INTENT_KEYWORDS):
        return "universal"
    return "excel"


def continue_to_details(window, *, force_excel: bool = False):
    if window._state.get("task_id"):
        window.status.setText("当前表格任务仍在会话中。请回到表格核对，或结束当前任务后新建。")
        return
    goal = window.fields["goal"].text().strip()
    if not goal:
        window.status.setText("请先描述任务目标，或直接点击下方任意场景入口 / 进入角落伴侣。")
        window.e18_goal.setFocus()
        return
    if len(goal) > 2000:
        window.status.setText("任务目标最多可输入 2000 字符。")
        return

    if not force_excel:
        intent = detect_home_intent(goal)
        if intent == "universal" and hasattr(window, "universal_guide_page"):
            page = window.universal_guide_page
            page.goal_input.setPlainText(goal)
            if not page._windows:
                QTimer.singleShot(40, page.refresh_windows)
            show_page(window, "universal")
            window.status.setText("已自动切入「桌面指引」：请选择任意桌面窗口后即可开始高亮引导。")
            return
        if intent == "document" and hasattr(window, "document_studio_page"):
            page = window.document_studio_page
            page.goal_input.setPlainText(goal)
            show_page(window, "document")
            window.status.setText("已自动切入「文档审阅」：请选择要只读审阅的文档或代码文件。")
            return

    window.e18_intent_summary.setText(goal)
    window.e18_new_stack.setCurrentIndex(1)
    window.content_scroll.verticalScrollBar().setValue(0)
    window.e19_pick.setFocus()


def show_scope_details(window):
    window.e18_new_stack.setCurrentIndex(2)
    window.content_scroll.verticalScrollBar().setValue(0)


def reset_form(window):
    if getattr(window, "_state", {}).get("task_id"):
        window.status.setText("当前任务已存在；如需更换任务，请先撤销读取或结束当前任务。")
        return
    for field in window.fields.values():
        field.clear()
    window.persist.setChecked(False)
    window.e19_observe_consent.setChecked(False)
    window.e19_cloud_consent.setChecked(False)
    window._probed = None
    window.e19_workbook_label.setText("尚未选择工作簿")
    window.preview.clear()
    window._token = None
    window._form_dirty = True
    window.e18_goal_summary.setText("目标：尚未填写")
    window.e18_new_stack.setCurrentIndex(0)
    window.status.setText("已清空任务草案；尚未读取工作簿，也未发送任何内容。")
    window._refresh_buttons()
