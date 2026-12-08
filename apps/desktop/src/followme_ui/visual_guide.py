"""Plain-data Qt visual guide. No Excel/core imports, input injection or writes."""
from time import monotonic
from uuid import UUID

from PySide6.QtCore import QEasingCurve, QObject, QPointF, QRect, QRectF, QTimer, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


class GeometryInvalid(ValueError):
    """Caller supplied an invalid/param error in the target geometry."""


class ScreenLayoutUnsupported(ValueError):
    """The screen layout genuinely cannot be mapped under the single-screen rule."""


class TargetOccluded(Exception):
    """The authorized target window is hidden, minimized or covered by another window."""


def logical_target(geometry, screen_rect, ratio):
    """Single-screen mapping only; refuse layouts with uncertain pixel origins."""
    if type(geometry) is not dict or type(geometry.get("visible")) is not bool:
        raise ValueError("定位格式无效")
    if not geometry["visible"]:
        return None
    rect, dpi = geometry.get("rect"), geometry.get("dpi")
    if (type(rect) is not list or len(rect) != 4 or any(type(v) is not int or abs(v)>100000 for v in rect)
            or type(dpi) is not int or not 72 <= dpi <= 384 or abs(dpi/96-ratio)>0.02
            or screen_rect.topLeft().x() != 0 or screen_rect.topLeft().y() != 0):
        raise ValueError("当前屏幕DPI或坐标布局不支持可靠显示")
    left, top, right, bottom = rect
    if right-left < 6 or bottom-top < 6:
        raise ValueError("目标尺寸无效")
    mapped = QRect(round(left/ratio), round(top/ratio), round((right-left)/ratio), round((bottom-top)/ratio))
    if not screen_rect.contains(mapped):
        raise ValueError("目标不在受支持的单屏可见区域内")
    return mapped


def map_multiscreen_target(rect, screen_rect, ratio):
    """Map physical desktop coordinates onto any monitor (primary or extended)."""
    if (type(rect) is not list or len(rect) != 4
            or any(type(v) is not int or abs(v) > 100000 for v in rect)
            or ratio <= 0 or not 0.75 <= ratio <= 4.0):
        raise ValueError("当前屏幕DPI或坐标布局不支持可靠显示")
    left, top, right, bottom = rect
    if right - left < 6 or bottom - top < 6:
        raise ValueError("目标尺寸无效")
    sx, sy = screen_rect.x(), screen_rect.y()
    if sx == 0 and sy == 0:
        mapped = QRect(
            round(left / ratio),
            round(top / ratio),
            round((right - left) / ratio),
            round((bottom - top) / ratio),
        )
        if screen_rect.contains(mapped):
            return mapped
        clamped = mapped.intersected(screen_rect)
        if clamped.width() >= 6 and clamped.height() >= 6:
            return clamped
        raise ValueError("目标不在受支持的屏幕可见区域内")
    # Secondary / extended screen: Qt6 on Windows exposes native origin (sx, sy)
    # with logical dimensions scaled by ratio; also handle uniform-DPI logical offsets.
    candidates = [
        QRect(
            sx + round((left - sx) / ratio),
            sy + round((top - sy) / ratio),
            round((right - left) / ratio),
            round((bottom - top) / ratio),
        ),
        QRect(
            round(left / ratio),
            round(top / ratio),
            round((right - left) / ratio),
            round((bottom - top) / ratio),
        ),
    ]
    for cand in candidates:
        if screen_rect.contains(cand):
            return cand
    for cand in candidates:
        clamped = cand.intersected(screen_rect)
        if clamped.width() >= 6 and clamped.height() >= 6:
            return clamped
    raise ValueError("目标不在当前扩展屏可见区域内")


class CellOverlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("FollowMe 单元格视觉指引")
        self._target, self._caption = QRect(), ""
        self._breathing = False
        self._pulse = QVariantAnimation(self)
        self._pulse.setDuration(520)
        self._pulse.setStartValue(1.0)
        self._pulse.setEndValue(0.0)
        self._pulse.valueChanged.connect(lambda _: self.update())

    def hideEvent(self, event):
        self._pulse.stop()
        super().hideEvent(event)

    def present(self, target, caption, screen, *, breathing: bool = False):
        breathing = bool(breathing)
        region = target.adjusted(-290, -100, 290, 100).intersected(screen)
        local = target.translated(-region.x(), -region.y())
        # Same geometry/caption/breathing while already visible: no setGeometry/show, no repaint.
        if (self.isVisible() and self.geometry() == region
                and self._target == local and self._caption == caption
                and self._breathing == breathing):
            return
        if self.geometry() != region:
            self.setGeometry(region)
        new_target = not self.isVisible() or self._caption != caption or self._breathing != breathing
        self._target, self._caption, self._breathing = local, caption, breathing
        if new_target:
            self._pulse.stop()
            if breathing:
                self._pulse.setDuration(1400)
                self._pulse.setEasingCurve(QEasingCurve.Type.InOutSine)
                self._pulse.setKeyValues([(0.0, 0.25), (0.5, 1.0), (1.0, 0.25)])
                self._pulse.setLoopCount(-1)
            else:
                self._pulse.setDuration(520)
                self._pulse.setEasingCurve(QEasingCurve.Type.Linear)
                self._pulse.setKeyValues([(0.0, 1.0), (1.0, 0.0)])
                self._pulse.setLoopCount(1)
            self._pulse.start()
        self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        target = QRectF(self._target).adjusted(-2, -2, 2, 2)
        accent = QColor("#C96442")
        glow = QColor("#E07B57")

        # 1. Guidy-style breathing outer spotlight halo
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pulse = self._pulse.currentValue() or 0
        if pulse:
            halo = QColor(glow)
            halo.setAlpha(round(135 * pulse))
            spread = 9.0 * (1.0 - pulse) + 2.0
            painter.setPen(QPen(halo, 3.5))
            painter.drawRoundedRect(target.adjusted(-spread, -spread, spread, spread), 8, 8)

        # Soft ambient fill tint inside target (ultra-light so text stays 100% crisp)
        fill = QColor(accent)
        fill.setAlpha(20)
        painter.setBrush(fill)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(target, 6, 6)

        # Crisp white contrast buffer + precision 2.5px terracotta focus ring
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 235), 5.5))
        painter.drawRoundedRect(target, 6, 6)
        painter.setPen(QPen(accent, 2.5))
        painter.drawRoundedRect(target, 6, 6)

        # 2. Measure floating step pill dynamically
        font = painter.font()
        font.setFamily("Microsoft YaHei UI")
        font.setPointSizeF(9.5)
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        max_w = min(268, max(120, self.width() - 16))
        text_w = min(max_w - 34, fm.horizontalAdvance(self._caption) + 8)
        pill_w = max(112, min(max_w, text_w + 34))
        pill_h = 34

        use_right = target.right() + pill_w + 34 < self.width()
        tip = QPointF(target.right() + 5 if use_right else target.left() - 5, target.center().y())
        if target.left() < 12 and target.right() > self.width() - 12:
            tip = QPointF(target.center().x(), target.top() - 5 if target.top() > 18 else target.bottom() + 5)
        tip = QPointF(max(5, min(tip.x(), self.width() - 5)), max(5, min(tip.y(), self.height() - 5)))

        label_x = target.right() + 26 if use_right else target.left() - pill_w - 26
        label_x = max(6, min(label_x, self.width() - pill_w - 6))
        label_y = target.center().y() - pill_h / 2.0 - 14
        if label_y < 6:
            label_y = min(self.height() - pill_h - 6, target.bottom() + 14)
        label_y = max(6, min(label_y, self.height() - pill_h - 6))
        box = QRectF(label_x, label_y, pill_w, pill_h)

        # 3. Clean sleek pointer line + crisp arrowhead from pill to spotlight
        tail = QPointF(box.left() + 4 if use_right else box.right() - 4, box.center().y())
        painter.setPen(QPen(QColor(255, 255, 255, 220), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(tail, tip)
        painter.setPen(QPen(accent, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(tail, tip)

        dx = tip.x() - tail.x()
        dy = tip.y() - tail.y()
        dist = (dx * dx + dy * dy) ** 0.5 or 1.0
        ux, uy = dx / dist, dy / dist
        px, py = -uy, ux
        painter.setBrush(accent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([
            tip,
            QPointF(tip.x() - ux * 11 + px * 5, tip.y() - uy * 11 + py * 5),
            QPointF(tip.x() - ux * 11 - px * 5, tip.y() - uy * 11 - py * 5),
        ]))

        # 4. Dark-frosted floating step pill with soft shadow
        for spread, alpha in ((4, 18), (2, 30)):
            painter.setBrush(QColor(15, 14, 13, alpha))
            painter.drawRoundedRect(box.adjusted(-spread, -spread + 2, spread, spread + 2), 11, 11)
        painter.setBrush(QColor(24, 24, 27, 240))
        painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
        painter.drawRoundedRect(box, 10, 10)

        # Terracotta live indicator dot inside pill
        dot_cx = box.left() + 14
        dot_cy = box.center().y()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(224, 123, 87, 70))
        painter.drawEllipse(QPointF(dot_cx, dot_cy), 6.0, 6.0)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(dot_cx, dot_cy), 3.3, 3.3)

        # Crisp white step caption
        painter.setPen(QColor("#FAF9F5"))
        text_rect = QRectF(box.left() + 24, box.top(), box.width() - 32, box.height())
        elided = fm.elidedText(self._caption, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)


class _Relay(QObject):
    finished = Signal(object)


class VisualGuide(QObject):
    message = Signal(str)
    invalidated = Signal()
    observation_required = Signal(str)
    trace = Signal(object)

    def __init__(self, client, parent=None, *, clock=monotonic, target_probe=None):
        super().__init__(parent)
        self.client, self.clock = client, clock
        self.target_probe = target_probe or self._native_target_visible
        self.overlay = CellOverlay()
        self.active = self._inflight = False
        self._generation = 0
        self._last_sent = self._last_visible = -1000.0
        self._started = 0.0
        self._awaiting_since = None
        self._source = self._address = None
        self._last_geometry_valid = False
        self._last_hwnd = None
        self._last_physical_rect = None
        self._hold_deadline = 0.0
        self._disposed = False
        self.relay = _Relay(self)
        self.relay.finished.connect(self._done, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.hold_timer = QTimer(self)
        self.hold_timer.setInterval(200)
        self.hold_timer.timeout.connect(self._hold_tick)
        QGuiApplication.instance().applicationStateChanged.connect(self._app_changed)

    def _app_changed(self, state):
        if state == Qt.ApplicationState.ApplicationActive:
            # No-activate tool windows can still change Qt's application state.
            # Expedite the native check instead of hiding our own fresh frame
            # in response to that toolkit-only transition.
            self._last_sent = -1000.0

    def _emit(self, event, reason="", **extra):
        if self._disposed:
            return
        payload = dict(at=self.clock(), event=event, reason=reason,
                       source=self._source, address=self._address,
                       active=self.active, overlay=self.overlay.isVisible())
        payload.update(extra)
        try:
            self.trace.emit(payload)
        except Exception:
            pass

    def _native_target_visible(self):
        if not self._last_hwnd or not self._last_physical_rect:
            return False
        try:
            import ctypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            try:
                hwnd = int(self._last_hwnd)
                if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
                    return False
                if int(user32.GetForegroundWindow()) != hwnd:
                    return False
                left, top, right, bottom = self._last_physical_rect

                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                hit = user32.WindowFromPoint(POINT((left + right) // 2, (top + bottom) // 2))
                root = user32.GetAncestor(hit, 2) or hit
                return int(root) == hwnd or int(hit) == hwnd
            finally:
                user32.SetThreadDpiAwarenessContext(previous)
        except Exception:
            return False

    def _hide(self, reason):
        if self.overlay.isVisible():
            self._emit("overlay_hide", reason)
        self._last_geometry_valid = False
        self.overlay.hide()

    def start(self, source_id, address):
        UUID(source_id)
        self.stop("restart")
        self._source, self._address = source_id, address
        self._started = self.clock()
        self._last_sent = -1000.0
        self._last_visible = -1000.0
        self._last_geometry_valid = False
        self._last_hwnd = None
        self._last_physical_rect = None
        self._awaiting_since = self.clock()
        self.active = True
        self.timer.start()
        self._emit("locate_start", "start")
        self.message.emit("已启动所选单元格定位；请切回Excel查看高亮框和箭头。坐标定位由本地完成，不会替你改表。")
        self._tick()

    def suspend(self):
        # Pause LOCATE polling while a background read is in flight. Keep the
        # last frame only while the target is still confirmably visible.
        self._generation += 1
        self._inflight = False
        self.active = False
        self.timer.stop()
        hold_ok = (self._last_geometry_valid and self.overlay.isVisible()
                   and bool(self.target_probe()))
        if hold_ok:
            self._hold_deadline = self.clock() + 3.0
            self.hold_timer.start()
            self._emit("overlay_hold_start", "read_in_flight", deadline=self._hold_deadline)
        else:
            self._emit("suspend_hide_check", "no_trusted_visible_frame")
            self._hide("suspend_no_trusted_frame")

    def _hold_tick(self):
        if not self.overlay.isVisible():
            self.hold_timer.stop()
            return
        if self.clock() > self._hold_deadline:
            self.hold_timer.stop()
            self._hide("hold_timeout")
            self._emit("hold_timeout", "hold_timeout")
            return
        if not bool(self.target_probe()):
            self.hold_timer.stop()
            self._hide("hold_target_not_visible")
            self._emit("hold_target_not_visible", "target_not_visible")

    def resume_with(self, source_id, address):
        # Continue the SAME guidance with the newest evidence id for the target.
        UUID(source_id)
        self._generation += 1
        self._inflight = False
        self._source, self._address = source_id, address
        self._last_sent = -1000.0
        hold_ok = self._last_geometry_valid and self.overlay.isVisible()
        self.hold_timer.stop()
        if not hold_ok:
            self._hide("resume_no_frame")
        self._awaiting_since = self.clock()
        self.active = True
        self._emit("locate_resume", "new_evidence", awaiting=self._awaiting_since)
        self.timer.start()
        self._tick()

    def present_rect(self, geometry, caption, native_hwnd=None, *, breathing: bool = False):
        if (type(geometry) is not dict or any(type(geometry.get(k)) is not int
                for k in ("left", "top", "right", "bottom"))):
            raise GeometryInvalid("几何参数无效")
        rect = [geometry["left"], geometry["top"], geometry["right"], geometry["bottom"]]
        primary = QGuiApplication.primaryScreen()
        if primary is None:
            raise ScreenLayoutUnsupported("没有可用屏幕")
        screens = list(QGuiApplication.screens() or [primary])
        # Match physical coordinates against primary first, then any extended display.
        chosen_screen = None
        mapped = None
        ordered_screens = [primary] + [s for s in screens if s is not primary]
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        for scr in ordered_screens:
            r = scr.devicePixelRatio() or 1.0
            sg = scr.geometry()
            # Check physical rect hit against this screen's virtual desktop span
            phys_w = round(sg.width() * r)
            phys_h = round(sg.height() * r)
            if (sg.x() <= cx <= sg.x() + phys_w and sg.y() <= cy <= sg.y() + phys_h) or (
                round(sg.x() * r) <= cx <= round((sg.x() + sg.width()) * r)
                and round(sg.y() * r) <= cy <= round((sg.y() + sg.height()) * r)
            ):
                try:
                    if sg.x() == 0 and sg.y() == 0:
                        payload = dict(visible=True, rect=rect, dpi=int(round(96 * r)))
                        mapped = logical_target(payload, sg, r)
                    else:
                        mapped = map_multiscreen_target(rect, sg, r)
                    if mapped is not None:
                        chosen_screen = scr
                        break
                except ValueError:
                    continue
        if mapped is None or chosen_screen is None:
            # Final fallback: try logical_target on primary or map_multiscreen_target across screens
            last_err = "目标不可见或不在受支持屏幕内"
            for scr in ordered_screens:
                r = scr.devicePixelRatio() or 1.0
                sg = scr.geometry()
                try:
                    mapped = map_multiscreen_target(rect, sg, r)
                    chosen_screen = scr
                    break
                except ValueError as exc:
                    last_err = str(exc)
            if mapped is None or chosen_screen is None:
                raise ScreenLayoutUnsupported(last_err) from None
        self.overlay.present(mapped, caption, chosen_screen.geometry(), breathing=breathing)

    def stop(self, reason="stop"):
        self._generation += 1
        self.active = self._inflight = False
        self.timer.stop()
        self.hold_timer.stop()
        self._hide(reason or "stop")

    def dispose(self):
        self._disposed = True
        self.stop("dispose")
        self.overlay.deleteLater()

    def _tick(self):
        now = self.clock()
        awaiting_grace = (self._awaiting_since is not None
                          and now - self._awaiting_since <= 0.6)
        if now-self._last_visible > 0.6 and not awaiting_grace:
            self._hide("expiry")
        if not self.active:
            return
        if now-self._started >= 60:
            self.stop()
            self.message.emit("本次视觉显示已到期，请重新读取后继续。读取许可未因此改变。")
            return
        # The worker first checks its cached native foreground HWND. Background
        # checks read no cells and consume no Co/locate budget. Qt app state is
        # only an early hide hint: it was stale during real Windows focus tests.
        if self._inflight or now-self._last_sent < 0.25:
            return
        self._inflight = True
        generation, sent = self._generation, now
        self._last_sent = sent
        self._emit("locate_send", "poll", generation=generation)
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            self.relay.finished.emit((generation, sent, payload, error))
        try:
            self.client.request("LOCATE", {"snapshot_id":self._source}).add_done_callback(completed)
        except Exception as failure:
            self.relay.finished.emit((generation, sent, None, failure))

    def _done(self, result):
        generation, sent, payload, error = result
        if generation != self._generation or not self.active:
            return
        self._inflight = False
        if error:
            code = getattr(error, "code", None)
            if code in ("EXCEL_BUSY", "LOCATE_CELL_CHANGED"):
                self._emit("locate_result", code.lower())
                self.stop(code.lower())
                self.observation_required.emit(code)
                return
            self._emit("locate_result", "error", error_type=type(error).__name__)
            self.stop("locate_error")
            self.invalidated.emit()
            self.message.emit("视觉指引已停止："+str(error))
            return
        try:
            if payload.get("source_snapshot_id") != self._source or payload.get("ref",{}).get("address") != self._address:
                raise ValueError("定位结果与所选证据不一致")
            if len(QGuiApplication.screens()) != 1:
                raise ValueError("首版视觉定位只支持单显示器")
            screen = QGuiApplication.primaryScreen()
            target = logical_target(payload["geometry"], screen.geometry(), screen.devicePixelRatio())
            if target is None or self.clock()-sent > 0.6:
                self._emit("locate_result", "not_visible_or_expired")
                self._hide("locate_not_visible_or_expired")
                return
            self._awaiting_since = None
            self._last_visible = sent
            self._last_geometry_valid = True
            geometry = payload.get("geometry") or {}
            self._last_hwnd = geometry.get("hwnd")
            self._last_physical_rect = geometry.get("rect")
            self.overlay.present(target, f"{self._address} · 请操作此处", screen.geometry())
            self._emit("locate_result", "presented", hwnd=self._last_hwnd,
                       rect=self._last_physical_rect)
        except (ValueError, TypeError, KeyError, AttributeError) as failure:
            self._emit("locate_result", "error", error_type=type(failure).__name__)
            self.stop("locate_error")
            self.invalidated.emit()
            self.message.emit("视觉指引已停止："+str(failure))
