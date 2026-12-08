"""FollowMe Studio Design System — warm editorial minimalism.

Pure Qt presentation helpers (tokens, QSS, vector icons, smooth transitions).
Never imports core, COM, Win32, or network modules.
"""
from math import cos, pi, sin

from PySide6.QtCore import (
    QEasingCurve, QPointF, QPropertyAnimation,
    QRectF, Qt, QVariantAnimation,
)
from PySide6.QtGui import (
    QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import (
    QProxyStyle, QStackedWidget, QStyle, QWidget,
)

THEMES = {
    "light": {
        "name": "light",
        "label": "浅色暖白",
        "bg_canvas": "#FAF9F5",
        "bg_sidebar": "#F3F2EC",
        "bg_card": "#FFFFFF",
        "bg_inset": "#F5F4EE",
        "bg_hover": "#ECEAE2",
        "bg_active_nav": "#E8E5DC",
        "border": "#E5E3DA",
        "border_strong": "#D2CFC4",
        "divider": "#EAE8DF",
        "ink": "#1A1918",
        "ink_secondary": "#57544E",
        "ink_muted": "#87837A",
        "ink_disabled": "#B8B4AA",
        "primary_bg": "#18181B",
        "primary_hover": "#2E2E33",
        "primary_pressed": "#09090B",
        "primary_ink": "#FFFFFF",
        "accent": "#C96442",
        "accent_soft": "#FBF0EC",
        "accent_border": "#F0CFC3",
        "soft_bg": "#F2F0E9",
        "soft_hover": "#E8E5DC",
        "soft_ink": "#292724",
        "ghost_bg": "#FFFFFF",
        "ghost_hover": "#F5F4EE",
        "ghost_ink": "#4A4741",
        "ok_bg": "#EDF7F0",
        "ok_border": "#C5E6CF",
        "ok_ink": "#1B6E3D",
        "warn_bg": "#FEF6E7",
        "warn_border": "#F2D7A7",
        "warn_ink": "#9A5B13",
        "bad_bg": "#FDF0EE",
        "bad_border": "#F2C5BE",
        "bad_ink": "#B42318",
        "muted_bg": "#F2F1EC",
        "muted_border": "#E4E2D9",
        "muted_ink": "#6E6B64",
        "table_alt": "#FCFBFA",
        "table_sel": "#F2EBE5",
        "msg_assistant": "#F4F3EE",
        "msg_user": "#18181B",
        "msg_user_ink": "#FFFFFF",
        "scroll_handle": "#D7D4C9",
        "scroll_hover": "#BEB9AC",
        "shadow": (20, 18, 15),
    },
    "dark": {
        "name": "dark",
        "label": "深色炭黑",
        "bg_canvas": "#141413",
        "bg_sidebar": "#1A1A18",
        "bg_card": "#1F1F1D",
        "bg_inset": "#262623",
        "bg_hover": "#2C2C28",
        "bg_active_nav": "#2F2E29",
        "border": "#2E2D29",
        "border_strong": "#3F3E38",
        "divider": "#282723",
        "ink": "#F3F2EC",
        "ink_secondary": "#B4B0A6",
        "ink_muted": "#837F76",
        "ink_disabled": "#57544D",
        "primary_bg": "#F3F2EC",
        "primary_hover": "#E2E0D8",
        "primary_pressed": "#D2CFC4",
        "primary_ink": "#141413",
        "accent": "#DE7C5A",
        "accent_soft": "#2F211C",
        "accent_border": "#57372B",
        "soft_bg": "#272724",
        "soft_hover": "#32312D",
        "soft_ink": "#ECEAE2",
        "ghost_bg": "#1F1F1D",
        "ghost_hover": "#2B2B27",
        "ghost_ink": "#C9C5BC",
        "ok_bg": "#162B1F",
        "ok_border": "#265239",
        "ok_ink": "#6EE7A0",
        "warn_bg": "#2E2313",
        "warn_border": "#5C431C",
        "warn_ink": "#F6C46A",
        "bad_bg": "#321A19",
        "bad_border": "#632D2A",
        "bad_ink": "#F9968E",
        "muted_bg": "#242421",
        "muted_border": "#33322D",
        "muted_ink": "#9C988F",
        "table_alt": "#1A1A18",
        "table_sel": "#2E2723",
        "msg_assistant": "#262623",
        "msg_user": "#F3F2EC",
        "msg_user_ink": "#141413",
        "scroll_handle": "#3E3D37",
        "scroll_hover": "#55534B",
        "shadow": (0, 0, 0),
    },
}


def tokens(theme="light"):
    return THEMES["dark" if theme == "dark" else "light"]


class FollowMeStyle(QProxyStyle):
    """Fusion-based proxy style with crisp vector checkboxes at any DPI."""

    def __init__(self, theme="light"):
        super().__init__("Fusion")
        self._theme = theme

    def set_theme(self, theme):
        self._theme = "dark" if theme == "dark" else "light"

    def pixelMetric(self, metric, option=None, widget=None):
        if metric in (
            QStyle.PixelMetric.PM_IndicatorWidth,
            QStyle.PixelMetric.PM_IndicatorHeight,
        ):
            return 16
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_IndicatorArrowDown:
            t = tokens(self._theme)
            rect = QRectF(option.rect)
            cx, cy = rect.center().x(), rect.center().y()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(
                QColor(t["ink_secondary"]),
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            ))
            painter.drawPolyline(QPolygonF([
                QPointF(cx - 4.0, cy - 2.0),
                QPointF(cx, cy + 2.2),
                QPointF(cx + 4.0, cy - 2.0),
            ]))
            painter.restore()
            return
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            t = tokens(self._theme)
            rect = QRectF(option.rect).adjusted(1.0, 1.0, -1.0, -1.0)
            side = min(rect.width(), rect.height())
            box = QRectF(
                rect.center().x() - side / 2.0,
                rect.center().y() - side / 2.0,
                side,
                side,
            )
            checked = bool(option.state & QStyle.StateFlag.State_On)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if checked:
                fill = QColor(t["primary_bg"] if enabled else t["ink_disabled"])
                painter.setBrush(fill)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(box, 3.8, 3.8)
                pen = QPen(
                    QColor(t["primary_ink"]),
                    1.9,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(pen)
                x, y, w, h = box.x(), box.y(), box.width(), box.height()
                painter.drawPolyline(QPolygonF([
                    QPointF(x + w * 0.23, y + h * 0.52),
                    QPointF(x + w * 0.43, y + h * 0.72),
                    QPointF(x + w * 0.78, y + h * 0.29),
                ]))
            else:
                painter.setBrush(QColor(t["bg_card"] if enabled else t["bg_inset"]))
                border_color = t["ink"] if (hovered and enabled) else (
                    t["border_strong"] if enabled else t["border"]
                )
                painter.setPen(QPen(QColor(border_color), 1.4))
                painter.drawRoundedRect(box, 3.8, 3.8)
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


def build_stylesheet(theme="light"):
    t = tokens(theme)
    return f"""
QWidget {{
    color: {t["ink"]};
    font-family: "Segoe UI Variable Text", "Microsoft YaHei UI", "PingFang SC", "Noto Sans SC", sans-serif;
    font-size: 13px;
}}
QMainWindow, QDialog, QWidget#E18Root, QWidget#TaskStage, QWidget#TaskNewPage,
QStackedWidget#TaskPages, QStackedWidget#TaskDraftSteps {{
    background: {t["bg_canvas"]};
}}
QMainWindow#FollowMeMain {{
    background: transparent;
}}
QFrame#E18WindowFrame {{
    background: {t["bg_canvas"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 14px;
}}
QFrame#E18WindowFrame[maximized="true"] {{
    border: none;
    border-radius: 0px;
}}
QFrame#E18TitleBar {{
    background: {t["bg_sidebar"]};
    border-top-left-radius: 13px;
    border-top-right-radius: 13px;
    border-bottom: 1px solid {t["border"]};
}}
QFrame#E18TitleBar[maximized="true"] {{
    border-top-left-radius: 0px;
    border-top-right-radius: 0px;
}}
QPushButton#TitleWinBtn, QPushButton#TitleCloseBtn {{
    background: transparent;
    border: none;
    border-radius: 6px;
    color: {t["ink_secondary"]};
    padding: 0px;
}}
QPushButton#TitleWinBtn:hover {{
    background: {t["bg_hover"]};
    color: {t["ink"]};
}}
QPushButton#TitleCloseBtn:hover {{
    background: #DC3C32;
    color: #FFFFFF;
}}
QLabel {{
    background: transparent;
}}
QFrame#E18Sidebar {{
    background: {t["bg_sidebar"]};
    border-right: 1px solid {t["border"]};
    border-bottom-left-radius: 13px;
}}
QFrame#E18Sidebar[maximized="true"] {{
    border-bottom-left-radius: 0px;
}}
QLabel#E18BrandMark {{
    background: {t["primary_bg"]};
    color: {t["primary_ink"]};
    border-radius: 7px;
    font-size: 13px;
    font-weight: 700;
}}
QLabel#E18BrandName {{
    font-size: 14px;
    font-weight: 700;
    color: {t["ink"]};
    letter-spacing: -0.2px;
}}
QLabel#E18BrandSub, QLabel#E18Muted {{
    color: {t["ink_muted"]};
    font-size: 11px;
}}
QLabel#E18HeroTitle {{
    color: {t["ink"]};
    font-size: 28px;
    font-weight: 600;
    letter-spacing: -0.4px;
}}
QLabel#E18HeroSub {{
    color: {t["ink_secondary"]};
    font-size: 13px;
}}
QLabel#E18NavSection {{
    color: {t["ink_muted"]};
    font-size: 10px;
    font-weight: 600;
    padding: 4px 10px 2px 10px;
}}
QFrame#E18SidebarDivider {{
    background: {t["divider"]};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}
QFrame#TaskComposer {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 16px;
}}
QFrame#TaskComposer[focused="true"] {{
    border: 1.5px solid {t["accent"]};
}}
QPlainTextEdit#E18GoalInput {{
    background: transparent;
    color: {t["ink"]};
    border: none;
    border-radius: 8px;
    font-size: 14px;
    padding: 4px 2px;
    selection-background-color: {t["accent_soft"]};
    selection-color: {t["ink"]};
}}
QLabel#E18TaskTitle {{
    font-size: 19px;
    font-weight: 600;
    color: {t["ink"]};
}}
QLabel#E18CardTitle {{
    font-size: 13px;
    font-weight: 600;
    color: {t["ink"]};
}}
QLabel#E18FieldLabel {{
    color: {t["ink_secondary"]};
    font-size: 12px;
    font-weight: 500;
}}
QLabel#E18SectionLabel {{
    color: {t["ink_muted"]};
    font-size: 11px;
    font-weight: 500;
}}
QLabel#E18StepBadge {{
    background: {t["accent_soft"]};
    border: 1px solid {t["accent_border"]};
    border-radius: 10px;
    color: {t["accent"]};
    font-size: 11px;
    font-weight: 600;
    padding: 3px 10px;
}}
QFrame#E18GoalQuote {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border"]};
    border-left: 3px solid {t["accent"]};
    border-radius: 8px;
}}
QFrame#E18FocusCard {{
    background: {t["bg_card"]};
    border: 1px solid {t["border"]};
    border-left: 3px solid {t["accent"]};
    border-radius: 12px;
}}
QFrame#E18EmptyCard {{
    background: {t["bg_card"]};
    border: 1px solid {t["border"]};
    border-radius: 16px;
}}
QFrame#E18InsetCard {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}
QFrame[card="true"] {{
    background: {t["bg_card"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
}}
QFrame[card="true"][pulse="true"] {{
    border: 1.5px solid {t["accent"]};
}}
QPushButton {{
    background: {t["soft_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    color: {t["soft_ink"]};
    padding: 6px 12px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {t["soft_hover"]};
    border-color: {t["border_strong"]};
}}
QPushButton:pressed {{
    background: {t["bg_active_nav"]};
}}
QPushButton[role="nav"] {{
    text-align: left;
    border: 1px solid transparent;
    background: transparent;
    color: {t["ink_secondary"]};
    padding: 5px 9px;
    border-radius: 8px;
    font-weight: 500;
}}
QPushButton[role="nav"]:hover {{
    background: {t["bg_hover"]};
    color: {t["ink"]};
}}
QPushButton[role="nav"][active="true"] {{
    background: {t["bg_active_nav"]};
    border-color: {t["border"]};
    color: {t["ink"]};
    font-weight: 600;
}}
QPushButton[role="mode"] {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    color: {t["ink_secondary"]};
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton[role="mode"]:hover {{
    background: {t["bg_hover"]};
    color: {t["ink"]};
}}
QPushButton[role="mode"][active="true"] {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    color: {t["ink"]};
    font-weight: 600;
}}
QPushButton[role="primary"] {{
    background: {t["primary_bg"]};
    border: 1px solid {t["primary_bg"]};
    color: {t["primary_ink"]};
    font-weight: 600;
    padding: 7px 15px;
}}
QPushButton[role="primary"]:hover {{
    background: {t["primary_hover"]};
    border-color: {t["primary_hover"]};
}}
QPushButton[role="primary"]:pressed {{
    background: {t["primary_pressed"]};
}}
QPushButton[role="accent"] {{
    background: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: #FFFFFF;
    font-weight: 600;
    padding: 7px 15px;
}}
QPushButton[role="accent"]:hover {{
    background: #B55434;
    border-color: #B55434;
}}
QPushButton[role="soft"] {{
    background: {t["soft_bg"]};
    border: 1px solid {t["border"]};
    color: {t["soft_ink"]};
}}
QPushButton[role="soft"]:hover {{
    background: {t["soft_hover"]};
    border-color: {t["border_strong"]};
}}
QPushButton[role="ghost"] {{
    background: {t["ghost_bg"]};
    border: 1px solid {t["border"]};
    color: {t["ghost_ink"]};
}}
QPushButton[role="ghost"]:hover {{
    background: {t["ghost_hover"]};
    border-color: {t["border_strong"]};
    color: {t["ink"]};
}}
QPushButton[role="danger"] {{
    background: {t["ghost_bg"]};
    border: 1px solid {t["border"]};
    color: {t["bad_ink"]};
}}
QPushButton[role="danger"]:hover {{
    background: {t["bad_bg"]};
    border-color: {t["bad_border"]};
}}
QPushButton[role="example"] {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border"]};
    border-radius: 11px;
    color: {t["ink_secondary"]};
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 400;
}}
QPushButton[role="example"]:hover {{
    background: {t["bg_hover"]};
    border-color: {t["border_strong"]};
    color: {t["ink"]};
}}
QPushButton[role="link"] {{
    background: transparent;
    border: none;
    color: {t["ink_secondary"]};
    padding: 4px 6px;
    font-weight: 500;
}}
QPushButton[role="link"]:hover {{
    color: {t["ink"]};
    background: {t["bg_hover"]};
    border-radius: 6px;
}}
QPushButton:disabled {{
    background: {t["bg_inset"]};
    border-color: {t["divider"]};
    color: {t["ink_disabled"]};
}}
QPushButton[role="link"]:disabled {{
    background: transparent;
    border: none;
    color: {t["ink_disabled"]};
}}
QLabel[chip="true"] {{
    background: {t["muted_bg"]};
    border: 1px solid {t["muted_border"]};
    border-radius: 10px;
    color: {t["muted_ink"]};
    font-size: 11px;
    font-weight: 500;
    padding: 3px 9px;
}}
QLabel[chip="true"][tone="ok"] {{
    background: {t["ok_bg"]};
    border-color: {t["ok_border"]};
    color: {t["ok_ink"]};
}}
QLabel[chip="true"][tone="warn"] {{
    background: {t["warn_bg"]};
    border-color: {t["warn_border"]};
    color: {t["warn_ink"]};
}}
QLabel[chip="true"][tone="bad"] {{
    background: {t["bad_bg"]};
    border-color: {t["bad_border"]};
    color: {t["bad_ink"]};
}}
QLabel[chip="true"][tone="muted"] {{
    background: {t["muted_bg"]};
    border-color: {t["muted_border"]};
    color: {t["muted_ink"]};
}}
QLabel#E18StatusPill {{
    background: {t["ok_bg"]};
    border: 1px solid {t["ok_border"]};
    border-radius: 11px;
    color: {t["ok_ink"]};
    font-size: 11px;
    font-weight: 600;
    padding: 4px 11px;
}}
QLabel#E18StatusPill[tone="warn"] {{
    background: {t["warn_bg"]};
    border-color: {t["warn_border"]};
    color: {t["warn_ink"]};
}}
QLabel#E18StatusPill[tone="muted"] {{
    background: {t["muted_bg"]};
    border-color: {t["muted_border"]};
    color: {t["muted_ink"]};
}}
QLabel#E18StatusPill[tone="bad"] {{
    background: {t["bad_bg"]};
    border-color: {t["bad_border"]};
    color: {t["bad_ink"]};
}}
QLineEdit, QTextEdit, QPlainTextEdit {{
    background: {t["bg_card"]};
    color: {t["ink"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {t["accent_soft"]};
    selection-color: {t["ink"]};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {t["accent"]};
}}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled {{
    background: {t["bg_inset"]};
    color: {t["ink_disabled"]};
}}
QTextEdit#E18ErrorPanel {{
    background: {t["bad_bg"]};
    color: {t["bad_ink"]};
    border: 1px solid {t["bad_border"]};
    border-radius: 10px;
    padding: 8px 10px;
    font-size: 12px;
}}
QComboBox {{
    background: {t["bg_card"]};
    color: {t["ink"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 22px;
}}
QComboBox:hover {{
    border-color: {t["border_strong"]};
}}
QComboBox::drop-down {{
    border: none;
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
}}
QComboBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {t["ink_secondary"]};
    margin-right: 6px;
}}
QComboBox QAbstractItemView {{
    background: {t["bg_card"]};
    color: {t["ink"]};
    border: 1px solid {t["border_strong"]};
    selection-background-color: {t["bg_hover"]};
    selection-color: {t["ink"]};
    outline: none;
    padding: 4px;
}}
QCheckBox {{
    color: {t["ink"]};
    spacing: 8px;
    background: transparent;
}}
QCheckBox:disabled {{
    color: {t["ink_disabled"]};
}}
QListWidget {{
    background: {t["bg_card"]};
    color: {t["ink"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    outline: none;
    padding: 3px;
}}
QListWidget::item {{
    padding: 6px 9px;
    border-radius: 6px;
    color: {t["ink"]};
}}
QListWidget::item:hover {{
    background: {t["bg_inset"]};
}}
QListWidget::item:selected {{
    background: {t["bg_active_nav"]};
    color: {t["ink"]};
    font-weight: 600;
}}
QTableWidget {{
    background: {t["bg_card"]};
    color: {t["ink"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    gridline-color: {t["divider"]};
    alternate-background-color: {t["table_alt"]};
    selection-background-color: {t["table_sel"]};
    selection-color: {t["ink"]};
    outline: none;
}}
QTableWidget::item {{
    padding: 5px 8px;
    border: none;
}}
QTableWidget::item:selected {{
    background: {t["table_sel"]};
    color: {t["ink"]};
}}
QTableCornerButton::section {{
    background: {t["bg_inset"]};
    border: none;
    border-bottom: 1px solid {t["border"]};
    border-right: 1px solid {t["divider"]};
}}
QHeaderView::section {{
    background: {t["bg_inset"]};
    color: {t["ink_muted"]};
    border: none;
    border-bottom: 1px solid {t["border"]};
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QTabWidget::pane {{
    border: 1px solid {t["border"]};
    border-radius: 10px;
    background: {t["bg_card"]};
    padding: 8px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {t["ink_muted"]};
    padding: 7px 14px;
    border: none;
    border-bottom: 2px solid transparent;
    font-weight: 500;
    margin-right: 4px;
}}
QTabBar::tab:hover {{
    color: {t["ink"]};
}}
QTabBar::tab:selected {{
    color: {t["ink"]};
    font-weight: 600;
    border-bottom: 2px solid {t["accent"]};
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t["scroll_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0;
    background: transparent;
}}
QScrollBar:horizontal {{
    height: 7px;
    background: transparent;
}}
QScrollBar::handle:horizontal {{
    background: {t["scroll_handle"]};
    border-radius: 3px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0;
    background: transparent;
}}
QFrame#E18TopBar {{
    background: {t["bg_canvas"]};
    border-bottom: 1px solid {t["border"]};
}}
QFrame#E18BottomBar {{
    background: {t["bg_sidebar"]};
    border-top: 1px solid {t["border"]};
    border-bottom-right-radius: 13px;
}}
QFrame#E18BottomBar[maximized="true"] {{
    border-bottom-right-radius: 0px;
}}
QToolTip {{
    background: {t["primary_bg"]};
    color: {t["primary_ink"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 11px;
}}
QPushButton#HomeScenarioCard {{
    background: {t["bg_card"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
    padding: 0px;
    text-align: left;
}}
QPushButton#HomeScenarioCard:hover {{
    background: {t["bg_inset"]};
    border-color: {t["accent"]};
}}
QPushButton#HomeScenarioCard[featured="true"] {{
    border: 1px solid {t["border_strong"]};
}}
QPushButton#HomeScenarioCard[featured="true"]:hover {{
    border-color: {t["accent"]};
}}
QLabel#HomeScenarioTitle {{
    color: {t["ink"]};
    font-size: 13px;
    font-weight: 600;
    background: transparent;
}}
QLabel#HomeScenarioDesc {{
    color: {t["ink_muted"]};
    font-size: 11px;
    background: transparent;
}}
QLabel#HomeScenarioTag {{
    background: {t["bg_inset"]};
    color: {t["ink_secondary"]};
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 600;
}}
QLabel#HomeScenarioTag[tone="accent"] {{
    background: {t["accent_soft"]};
    color: {t["accent"]};
}}
QLabel#HomeHeroSubtitle {{
    color: {t["ink_muted"]};
    font-size: 13px;
}}
QLabel#HomeIntentBadge {{
    background: {t["bg_inset"]};
    color: {t["ink_secondary"]};
    border: 1px solid {t["border"]};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 500;
}}
QLabel#HomeIntentBadge[tone="accent"] {{
    background: {t["accent_soft"]};
    color: {t["accent"]};
    border-color: {t["accent"]};
}}
"""


def build_dock_stylesheet(theme="light"):
    t = tokens(theme)
    return build_stylesheet(theme) + f"""
QWidget#TaskDock {{
    background: transparent;
}}
QFrame#DockSurface {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 16px;
}}
QFrame#DockHeader {{
    background: {t["bg_sidebar"]};
    border-top-left-radius: 15px;
    border-top-right-radius: 15px;
    border-bottom: 1px solid {t["border"]};
}}
QFrame#DockHeader[folded="true"] {{
    border-radius: 15px;
    border-bottom: none;
}}
QWidget#DockContent {{
    background: transparent;
}}
QFrame#DockDivider {{
    background: {t["divider"]};
    border: none;
}}
QFrame#DockSafetyBar {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}
QFrame#DockComposer {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 18px;
}}
QFrame#DockComposer QLineEdit {{
    border: none;
    background: transparent;
    padding: 4px 4px;
    font-size: 12px;
    color: {t["ink"]};
}}
QPushButton#DockSend {{
    border-radius: 12px;
    padding: 0;
    font-size: 13px;
    font-weight: 700;
}}
QLabel#DockTask {{
    color: {t["ink"]};
    font-size: 13px;
    font-weight: 600;
}}
QLabel[message="assistant"], QLabel[message="user"] {{
    font-size: 12px;
    border-radius: 10px;
    padding: 7px 10px;
}}
QLabel[message="assistant"] {{
    background: {t["msg_assistant"]};
    border: 1px solid {t["border"]};
    color: {t["ink"]};
}}
QLabel[message="user"] {{
    background: {t["msg_user"]};
    color: {t["msg_user_ink"]};
}}
QPushButton#DockIconBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {t["ink_secondary"]};
    padding: 3px 6px;
    font-size: 12px;
}}
QPushButton#DockIconBtn:hover {{
    background: {t["bg_hover"]};
    color: {t["ink"]};
}}
QFrame#CornerPillSurface {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 22px;
}}
QPushButton#PillIconBtn {{
    background: transparent;
    border: none;
    border-radius: 16px;
    padding: 0px;
}}
QPushButton#PillIconBtn:hover {{
    background: {t["bg_hover"]};
}}
QPushButton#PillHintBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 14px;
    color: {t["ink_secondary"]};
    padding: 0px 12px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#PillHintBtn:hover {{
    background: {t["bg_hover"]};
    color: {t["ink"]};
}}
QPushButton#PillGuideBtn {{
    background: {t["accent"]};
    border: 1px solid {t["accent"]};
    border-radius: 14px;
    color: #FFFFFF;
    padding: 0px 13px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#PillGuideBtn:hover {{
    background: #B85636;
    border-color: #B85636;
}}
QPushButton#PillGuideBtn:disabled {{
    background: {t["soft_bg"]};
    border-color: {t["border"]};
    color: {t["ink_muted"]};
}}
QWidget#WhisperPopup, QWidget#ClarifyPopup {{
    background: transparent;
}}
QFrame#WhisperSurface {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 14px;
}}
QLabel#WhisperTitle {{
    color: {t["accent"]};
    font-size: 11px;
    font-weight: 600;
}}
QLabel#WhisperText {{
    color: {t["ink"]};
    font-size: 12.5px;
    line-height: 1.4;
}}
QFrame#ClarifySurface {{
    background: {t["bg_card"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 15px;
}}
QFrame#ClarifyComposer {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border_strong"]};
    border-radius: 15px;
}}
QFrame#ClarifyComposer QLineEdit {{
    border: none;
    background: transparent;
    padding: 3px 4px;
    font-size: 12px;
    color: {t["ink"]};
}}
"""


def build_dialog_stylesheet(theme="light"):
    t = tokens(theme)
    return build_stylesheet(theme) + f"""
QDialog {{
    background: {t["bg_canvas"]};
    color: {t["ink"]};
}}
QFrame#DialogBanner {{
    background: {t["bg_inset"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}
QFrame#DialogCard {{
    background: {t["bg_card"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
}}
"""


def paint_ribbon_f(painter, rect, theme="light", status_dot=None):
    """Paint the sculpted Ribbon-F FollowMe emblem inside rect."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    x0, y0, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    side = min(w, h)
    ox = x0 + (w - side) / 2.0
    oy = y0 + (h - side) / 2.0
    painter.translate(ox, oy)
    painter.scale(side / 100.0, side / 100.0)

    # 1. Rounded obsidian-warm squircle container with subtle tonal depth
    outer = QRectF(2.0, 2.0, 96.0, 96.0)
    bg_grad = QLinearGradient(8.0, 4.0, 92.0, 96.0)
    if theme == "dark":
        bg_grad.setColorAt(0.0, QColor("#292622"))
        bg_grad.setColorAt(1.0, QColor("#161513"))
    else:
        bg_grad.setColorAt(0.0, QColor("#24221F"))
        bg_grad.setColorAt(1.0, QColor("#121110"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg_grad)
    painter.drawRoundedRect(outer, 25.0, 25.0)

    # Subtle ambient terracotta radiance in top-right quadrant
    glow = QRadialGradient(68.0, 28.0, 56.0)
    glow.setColorAt(0.0, QColor(228, 128, 92, 54))
    glow.setColorAt(1.0, QColor(228, 128, 92, 0))
    painter.setBrush(glow)
    painter.drawRoundedRect(outer, 25.0, 25.0)

    # Fine specular rim
    rim_col = QColor(222, 128, 94, 92) if theme == "dark" else QColor(255, 244, 236, 36)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(rim_col, 2.2))
    painter.drawRoundedRect(QRectF(3.2, 3.2, 93.6, 93.6), 23.8, 23.8)
    painter.setPen(Qt.PenStyle.NoPen)

    # 2. Left Vertical Spine — Warm Ivory Silk Ribbon (user anchor axis)
    spine = QPainterPath()
    spine.addRoundedRect(QRectF(26.0, 22.0, 16.5, 57.0), 7.8, 7.8)
    spine_grad = QLinearGradient(26.0, 22.0, 42.5, 79.0)
    spine_grad.setColorAt(0.0, QColor("#FFFDF9"))
    spine_grad.setColorAt(0.65, QColor("#F0E9DF"))
    spine_grad.setColorAt(1.0, QColor("#D8CFC3"))
    painter.setBrush(spine_grad)
    painter.drawPath(spine)

    # 3. Middle Cross-Ribbon — Warm Peach-Terracotta Fold
    mid_path = QPainterPath()
    mid_path.addRoundedRect(QRectF(26.0, 46.5, 36.5, 14.5), 7.2, 7.2)
    mid_grad = QLinearGradient(26.0, 46.5, 62.5, 61.0)
    mid_grad.setColorAt(0.0, QColor("#F4B297"))
    mid_grad.setColorAt(0.55, QColor("#E28260"))
    mid_grad.setColorAt(1.0, QColor("#CA6341"))
    painter.setBrush(mid_grad)
    painter.drawPath(mid_path)

    # Soft overlapping fold shadow where mid-ribbon wraps over spine
    fold_mid = QPainterPath()
    fold_mid.addRoundedRect(QRectF(26.0, 46.5, 16.5, 14.5), 7.2, 7.2)
    painter.setBrush(QColor(255, 245, 238, 48))
    painter.drawPath(fold_mid)

    # 4. Top Guiding Ribbon — Sculpted Aerodynamic Terracotta Fold (slanted tip!)
    top_path = QPainterPath()
    top_path.moveTo(33.5, 21.5)
    top_path.lineTo(71.5, 21.5)
    top_path.quadTo(79.0, 21.5, 76.5, 28.8)
    top_path.lineTo(75.0, 32.2)
    top_path.quadTo(73.2, 37.0, 66.8, 37.0)
    top_path.lineTo(33.5, 37.0)
    top_path.quadTo(26.0, 37.0, 26.0, 29.2)
    top_path.quadTo(26.0, 21.5, 33.5, 21.5)
    top_path.closeSubpath()

    top_grad = QLinearGradient(26.0, 21.5, 77.5, 37.0)
    top_grad.setColorAt(0.0, QColor("#F6A484"))
    top_grad.setColorAt(0.42, QColor("#E17B56"))
    top_grad.setColorAt(1.0, QColor("#C65B38"))
    painter.setBrush(top_grad)
    painter.drawPath(top_path)

    # Subtle glossy edge refraction on top-left corner fold
    refract = QPainterPath()
    refract.addRoundedRect(QRectF(26.0, 21.5, 16.5, 15.5), 7.5, 7.5)
    ref_grad = QLinearGradient(26.0, 21.5, 42.5, 37.0)
    ref_grad.setColorAt(0.0, QColor(255, 250, 245, 128))
    ref_grad.setColorAt(1.0, QColor(255, 240, 230, 0))
    painter.setBrush(ref_grad)
    painter.drawPath(refract)

    # 5. Signature Companion Guidance Dot beside middle arm
    dot_grad = QRadialGradient(71.5, 53.0, 7.5)
    dot_grad.setColorAt(0.0, QColor("#FFFDF9"))
    dot_grad.setColorAt(0.7, QColor("#F5DFD3"))
    dot_grad.setColorAt(1.0, QColor("#DF8665"))
    painter.setBrush(dot_grad)
    painter.drawEllipse(QPointF(72.0, 53.8), 6.2, 6.2)

    painter.restore()

    # Optional zero-interruption status beacon dot at top-right corner
    if status_dot:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = tokens(theme)
        dot_colors = {
            "accent": QColor(t["accent"]),
            "ok": QColor("#22B06B"),
            "warn": QColor("#E59A2B"),
            "muted": QColor(t["ink_muted"]),
        }
        col = dot_colors.get(status_dot, QColor(t["accent"]))
        r = max(3.4, side * 0.145)
        cx = ox + side - r * 0.65
        cy = oy + r * 0.65
        painter.setPen(QPen(QColor(t["bg_card"]), max(1.6, side * 0.065)))
        painter.setBrush(col)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.restore()


def brand_pixmap(size=64, theme="light", status_dot=None, dpr=2):
    """Render a crisp high-DPI QPixmap of the Ribbon-F FollowMe icon."""
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    paint_ribbon_f(painter, QRectF(0, 0, size, size), theme=theme, status_dot=status_dot)
    painter.end()
    return px


_CACHED_NATIVE_HICONS: tuple[int, int] | None = None


def brand_ico_path():
    """Return the path to the multi-resolution Windows brand ICO if present."""
    from pathlib import Path
    candidate = Path(__file__).resolve().parents[2] / "assets" / "followme.ico"
    return candidate if candidate.is_file() else None


def set_windows_app_id(app_id: str = "FollowMe.Desktop.Companion.1") -> bool:
    """Bind the Windows taskbar slot to FollowMe instead of python.exe."""
    import sys
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        rc = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
        return rc == 0
    except Exception:
        return False


def apply_native_window_icon(widget) -> bool:
    """Push native BIG/SMALL HICONs from followme.ico onto a Qt top-level HWND."""
    global _CACHED_NATIVE_HICONS
    import sys
    if sys.platform != "win32" or widget is None:
        return False
    ico = brand_ico_path()
    if ico is None:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        if _CACHED_NATIVE_HICONS is None:
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            load_img = user32.LoadImageW
            load_img.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            load_img.restype = ctypes.c_void_p
            big = load_img(None, str(ico), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
            small = load_img(None, str(ico), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            if not big and not small:
                return False
            _CACHED_NATIVE_HICONS = (int(big or 0), int(small or 0))
        big_h, small_h = _CACHED_NATIVE_HICONS
        WM_SETICON = 0x0080
        send_msg = user32.SendMessageW
        send_msg.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        send_msg.restype = ctypes.c_ssize_t
        if big_h:
            send_msg(hwnd, WM_SETICON, 1, big_h)
        if small_h:
            send_msg(hwnd, WM_SETICON, 0, small_h)
        return bool(big_h or small_h)
    except Exception:
        return False


def brand_app_icon(theme="light"):
    """Build a multi-resolution QIcon for window titlebar, taskbar, and system tray."""
    ico = brand_ico_path()
    if ico is not None:
        loaded = QIcon(str(ico))
        if not loaded.isNull():
            return loaded
    qicon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128):
        qicon.addPixmap(brand_pixmap(sz, theme=theme, dpr=2))
    return qicon


class BrandGlyph(QWidget):
    """Sculpted Ribbon-F brand emblem widget with optional quiet status beacon dot."""

    def __init__(self, size=28, theme="light", parent=None):
        super().__init__(parent)
        self._theme = theme
        self._status_dot = None
        self.setFixedSize(size, size)

    def set_theme(self, theme):
        self._theme = "dark" if theme == "dark" else "light"
        self.update()

    def set_status_dot(self, tone):
        if self._status_dot != tone:
            self._status_dot = tone
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_ribbon_f(
            painter,
            QRectF(0.0, 0.0, float(self.width()), float(self.height())),
            theme=self._theme,
            status_dot=self._status_dot,
        )
        painter.end()


def icon(kind, color="#57544E", size=16):
    """Code-native 2x retina Lucide-style stroke icons."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24.0, size / 24.0)
    pen = QPen(
        QColor(color),
        1.8,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def poly(pts):
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))

    if kind == "plus":
        painter.drawLine(12, 5, 12, 19)
        painter.drawLine(5, 12, 19, 12)
    elif kind == "layers":
        poly([(12, 3), (21, 8), (12, 13), (3, 8), (12, 3)])
        poly([(3, 13), (12, 18), (21, 13)])
        poly([(3, 17.5), (12, 22), (21, 17.5)])
    elif kind == "clock":
        painter.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        poly([(12, 7.5), (12, 12), (15.5, 14)])
    elif kind == "alert":
        painter.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        painter.drawLine(12, 8, 12, 12.5)
        painter.drawPoint(QPointF(12, 16))
    elif kind == "check_circle":
        painter.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        poly([(8.5, 12.2), (11, 14.8), (16, 9.5)])
    elif kind == "shield":
        path = QPainterPath(QPointF(12, 3))
        path.lineTo(19.5, 6.2)
        path.lineTo(19.5, 12.2)
        path.cubicTo(19.5, 16.8, 16.2, 19.8, 12, 21.2)
        path.cubicTo(7.8, 19.8, 4.5, 16.8, 4.5, 12.2)
        path.lineTo(4.5, 6.2)
        path.closeSubpath()
        painter.drawPath(path)
    elif kind == "message":
        path = QPainterPath(QPointF(4, 19.5))
        path.lineTo(5.6, 15.5)
        path.cubicTo(4.3, 13.7, 3.8, 11.5, 4.3, 9.2)
        path.cubicTo(5.2, 5.8, 8.4, 3.8, 12.2, 3.8)
        path.cubicTo(16.8, 3.8, 20.2, 7.1, 20.2, 11.4)
        path.cubicTo(20.2, 15.7, 16.8, 19.0, 12.2, 19.0)
        path.lineTo(7.5, 19.0)
        path.closeSubpath()
        painter.drawPath(path)
    elif kind == "settings":
        painter.drawEllipse(QPointF(12, 12), 3.0, 3.0)
        painter.drawEllipse(QPointF(12, 12), 6.8, 6.8)
        for n in range(6):
            a = n * pi / 3.0
            painter.drawLine(
                QPointF(12 + cos(a) * 7.2, 12 + sin(a) * 7.2),
                QPointF(12 + cos(a) * 9.5, 12 + sin(a) * 9.5),
            )
    elif kind == "pip":
        painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2.5, 2.5)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(12.2, 11.8, 6.2, 5.2), 1.2, 1.2)
    elif kind == "compass":
        painter.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        poly([(15.6, 8.4), (13.4, 13.4), (8.4, 15.6), (10.6, 10.6), (15.6, 8.4)])
    elif kind == "file_text":
        path = QPainterPath(QPointF(6, 3.5))
        path.lineTo(14.5, 3.5)
        path.lineTo(18.5, 7.5)
        path.lineTo(18.5, 20.5)
        path.lineTo(6, 20.5)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(9, 11.5, 15.5, 11.5)
        painter.drawLine(9, 15.5, 14, 15.5)
    elif kind == "table":
        painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2.2, 2.2)
        painter.drawLine(3.5, 9.5, 20.5, 9.5)
        painter.drawLine(9.5, 9.5, 9.5, 19.5)
    elif kind == "crosshair":
        painter.drawEllipse(QPointF(12, 12), 7.0, 7.0)
        painter.drawLine(12, 2.5, 12, 6.0)
        painter.drawLine(12, 18.0, 12, 21.5)
        painter.drawLine(2.5, 12, 6.0, 12)
        painter.drawLine(18.0, 12, 21.5, 12)
    elif kind == "sparkles":
        path = QPainterPath(QPointF(12, 3))
        path.quadTo(13.5, 10.5, 21, 12)
        path.quadTo(13.5, 13.5, 12, 21)
        path.quadTo(10.5, 13.5, 3, 12)
        path.quadTo(10.5, 10.5, 12, 3)
        painter.drawPath(path)
    elif kind == "sun":
        painter.drawEllipse(QPointF(12, 12), 4.2, 4.2)
        for n in range(8):
            a = n * pi / 4.0
            painter.drawLine(
                QPointF(12 + cos(a) * 6.8, 12 + sin(a) * 6.8),
                QPointF(12 + cos(a) * 9.2, 12 + sin(a) * 9.2),
            )
    elif kind == "moon":
        path = QPainterPath(QPointF(17.5, 14.5))
        path.cubicTo(14.0, 18.8, 7.5, 17.5, 6.2, 12.2)
        path.cubicTo(5.1, 7.6, 8.8, 3.8, 13.0, 4.2)
        path.cubicTo(10.2, 7.2, 10.6, 12.5, 14.5, 14.2)
        path.cubicTo(15.6, 14.7, 16.6, 14.7, 17.5, 14.5)
        painter.drawPath(path)
    elif kind == "refresh":
        painter.drawArc(QRectF(4.5, 4.5, 15, 15), 35 * 16, 290 * 16)
        poly([(16.5, 4.5), (19.5, 7.8), (15.5, 8.8)])
    elif kind == "arrow_up_right":
        painter.drawLine(7, 17, 17, 7)
        poly([(9.5, 7), (17, 7), (17, 14.5)])
    elif kind == "minus":
        painter.drawLine(5, 12, 19, 12)
    elif kind == "x":
        painter.drawLine(6.5, 6.5, 17.5, 17.5)
        painter.drawLine(17.5, 6.5, 6.5, 17.5)
    elif kind == "window":
        painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2.4, 2.4)
        painter.drawLine(3.5, 9.0, 20.5, 9.0)
        painter.drawPoint(QPointF(6.5, 6.8))
        painter.drawPoint(QPointF(9.0, 6.8))
    elif kind == "lightbulb":
        path = QPainterPath(QPointF(9.0, 15.5))
        path.cubicTo(6.6, 14.0, 6.0, 11.2, 7.2, 8.6)
        path.cubicTo(8.3, 6.2, 10.1, 4.8, 12.0, 4.8)
        path.cubicTo(13.9, 4.8, 15.7, 6.2, 16.8, 8.6)
        path.cubicTo(18.0, 11.2, 17.4, 14.0, 15.0, 15.5)
        painter.drawPath(path)
        painter.drawLine(9.4, 17.8, 14.6, 17.8)
        painter.drawLine(10.3, 20.2, 13.7, 20.2)
    elif kind == "minimize":
        painter.drawLine(6.5, 12.5, 17.5, 12.5)
    elif kind == "maximize":
        painter.drawRoundedRect(QRectF(6.5, 6.5, 11.0, 11.0), 1.6, 1.6)
    elif kind == "restore":
        painter.drawRoundedRect(QRectF(5.8, 8.2, 9.2, 9.2), 1.4, 1.4)
        poly([(9.0, 8.2), (9.0, 6.2), (17.8, 6.2), (17.8, 15.0), (15.0, 15.0)])
    elif kind == "chevron_down":
        poly([(7.0, 9.5), (12.0, 14.5), (17.0, 9.5)])
    elif kind == "chevron_right":
        poly([(9.5, 7.0), (14.5, 12.0), (9.5, 17.0)])
    else:
        painter.drawEllipse(QPointF(12, 12), 6, 6)
    painter.end()
    return QIcon(pixmap)


class _OldPageDissolveOverlay(QWidget):
    """Mathematically exact cross-dissolve overlay: pixel(t) = (1-t)*old + t*live_new.

    Paints ONLY the captured outgoing viewport snapshot at opacity (1 - t) over
    the real, live, natively laid-out incoming page underneath. Because the live
    page underneath is always 100% opaque at its true layout and native font
    hinting, there is ZERO background flash, ZERO dark/white blink, ZERO
    squished layout, and ZERO end-of-animation snap.
    """

    def __init__(self, parent, old_pixmap):
        super().__init__(parent)
        self._old = old_pixmap
        self._progress = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)

    def set_progress(self, value: float):
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, event):
        alpha = 1.0 - self._progress
        if alpha <= 0.005 or self._old is None or self._old.isNull():
            return
        painter = QPainter(self)
        painter.setOpacity(alpha)
        painter.drawPixmap(QPointF(0.0, 0.0), self._old)
        painter.end()


class SmoothPageStack(QStackedWidget):
    """QStackedWidget with zero-flash linear cross-dissolve transitions.

    Updates currentIndex() synchronously so state queries/tests see the new page
    immediately, while gently dissolving the captured outgoing snapshot over the
    live incoming page (1.0 -> 0.0 over ~165ms OutCubic).
    """

    def __init__(self, duration=165, *, slide_axis="y", slide_px=0, parent=None):
        super().__init__(parent)
        self._duration = int(duration)
        self._slide_axis = "x" if slide_axis == "x" else "y"
        self._slide_px = max(0, int(slide_px))
        self._anim = None
        self._out_overlay = None
        self._anim_start_size = None
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()

    def _overlay_host(self):
        parent = self.parentWidget()
        if parent is not None and parent.objectName() == "qt_scrollarea_viewport":
            return parent
        return self

    def _cleanup_anim(self):
        if self._anim is not None:
            try:
                self._anim.stop()
                self._anim.deleteLater()
            except RuntimeError:
                pass
            self._anim = None
        if self._out_overlay is not None:
            try:
                self._out_overlay.hide()
                self._out_overlay.deleteLater()
            except RuntimeError:
                pass
            self._out_overlay = None
        self._anim_start_size = None

    def _capture_host(self):
        host = self._overlay_host()
        if not self.isVisible() or self._duration <= 0 or host.width() <= 4 or host.height() <= 4:
            return None
        try:
            pixmap = host.grab(host.rect())
        except RuntimeError:
            return None
        return None if pixmap.isNull() else pixmap

    def _animate_transition(self, old_pixmap):
        self._cleanup_anim()
        if not self.isVisible() or self._duration <= 0 or old_pixmap is None or old_pixmap.isNull():
            return
        host = self._overlay_host()
        overlay = _OldPageDissolveOverlay(host, old_pixmap)
        overlay.setGeometry(0, 0, host.width(), host.height())
        overlay.show()
        overlay.raise_()

        anim = QVariantAnimation(self)
        anim.setDuration(self._duration)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(overlay.set_progress)
        anim.finished.connect(self._cleanup_anim)

        self._out_overlay = overlay
        self._anim = anim
        self._anim_start_size = host.size()
        anim.start()

    def resizeEvent(self, event):
        if self._anim is not None and self._anim_start_size is not None:
            host = self._overlay_host()
            dw = abs(host.width() - self._anim_start_size.width())
            dh = abs(host.height() - self._anim_start_size.height())
            if dw > 36 or dh > 36:
                self._cleanup_anim()
            elif self._out_overlay is not None:
                self._out_overlay.setGeometry(0, 0, host.width(), host.height())
        super().resizeEvent(event)

    def hideEvent(self, event):
        if self._anim is not None:
            self._cleanup_anim()
        super().hideEvent(event)

    def setCurrentIndex(self, index):
        previous = self.currentIndex()
        if index != previous and self._anim is not None:
            self._cleanup_anim()
        old_pixmap = self._capture_host() if index != previous else None
        super().setCurrentIndex(index)
        if index != previous:
            self._animate_transition(old_pixmap)

    def setCurrentWidget(self, widget):
        previous = self.currentWidget()
        if widget is not previous and self._anim is not None:
            self._cleanup_anim()
        old_pixmap = self._capture_host() if widget is not previous else None
        super().setCurrentWidget(widget)
        if widget is not previous:
            self._animate_transition(old_pixmap)


def attach_smooth_tab_transition(tab_widget, *, duration=140, slide_px=0):
    """Attach a zero-flash linear cross-dissolve to QTabWidget tab switches."""
    state = {"anim": None, "overlay": None, "last_px": None}

    def _cleanup():
        anim = state["anim"]
        if anim is not None:
            try:
                anim.stop()
                anim.deleteLater()
            except RuntimeError:
                pass
            state["anim"] = None
        ov = state["overlay"]
        if ov is not None:
            try:
                ov.hide()
                ov.deleteLater()
            except RuntimeError:
                pass
            state["overlay"] = None

    def _capture_current():
        if not tab_widget.isVisible():
            return
        cur = tab_widget.currentWidget()
        if cur is not None and cur.parentWidget() is not None and cur.width() > 4 and cur.height() > 4:
            try:
                px = cur.parentWidget().grab(cur.geometry())
                if not px.isNull():
                    state["last_px"] = px
            except RuntimeError:
                pass

    def _on_changed(index):
        _cleanup()
        old_px = state["last_px"]
        state["last_px"] = None
        if duration <= 0 or not tab_widget.isVisible() or old_px is None or old_px.isNull():
            return
        page = tab_widget.widget(index)
        if page is None or page.parentWidget() is None or page.width() <= 4 or page.height() <= 4:
            return
        overlay = _OldPageDissolveOverlay(page.parentWidget(), old_px)
        overlay.setGeometry(page.geometry())
        overlay.show()
        overlay.raise_()

        anim = QVariantAnimation(tab_widget)
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(overlay.set_progress)
        anim.finished.connect(_cleanup)
        state["overlay"] = overlay
        state["anim"] = anim
        anim.start()

    tab_widget.tabBar().tabBarClicked.connect(lambda _idx: _capture_current())
    tab_widget.currentChanged.connect(_on_changed)
    tab_widget._fm_tab_transition_cleanup = _cleanup
    return _cleanup


def smooth_scroll_to(scroll_area, target_value, *, duration=120):
    """Smoothly glide a QScrollArea's vertical scrollbar without blocking input."""
    bar = scroll_area.verticalScrollBar()
    target = max(bar.minimum(), min(int(target_value), bar.maximum()))
    prev = getattr(scroll_area, "_fm_scroll_anim", None)
    if prev is not None:
        try:
            prev.stop()
            prev.deleteLater()
        except RuntimeError:
            pass
    if bar.value() == target or duration <= 0 or not scroll_area.isVisible():
        bar.setValue(target)
        return
    anim = QPropertyAnimation(bar, b"value", scroll_area)
    anim.setDuration(duration)
    anim.setStartValue(bar.value())
    anim.setEndValue(target)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    scroll_area._fm_scroll_anim = anim
    anim.start()


def apply_widget_style(widget, theme="light"):
    """Apply the Fusion proxy style to checkboxes and combo boxes cleanly."""
    from PySide6.QtWidgets import QCheckBox, QComboBox

    style = getattr(widget, "_fm_proxy_style", None)
    if style is None:
        style = FollowMeStyle(theme)
        widget._fm_proxy_style = style
    else:
        style.set_theme(theme)
    for child in widget.findChildren(QCheckBox):
        child.setStyle(style)
    for child in widget.findChildren(QComboBox):
        child.setStyle(style)
