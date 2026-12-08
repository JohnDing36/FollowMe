"""The only wiring point. Backend choice does not enter ordinary components."""
from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt

from .application.presenter import Presenter
from .backends.demo import DemoBackend, DemoControls
from .backends.production_disabled import ProductionDisabledBackend
from .demo_controls.panel import DemoControlPanel
from .presentation.components.common import StateRelay
from .presentation.floating_panel import FloatingPanel
from .presentation.main_window import MainWindow


@dataclass
class Desktop:
    presenter: Presenter
    main: MainWindow
    floating: FloatingPanel
    timer: QTimer
    relay: StateRelay
    _delivery: object
    _detach_view: object
    _closed: bool = False

    def start(self):
        self.presenter.start()
        self.timer.start(200)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.timer.stop()
        self._detach_view()
        self.floating.hide()
        self.main.hide()
        self.presenter.stop().result(timeout=5)
        self._delivery.shutdown()
        self.relay.changed.disconnect()
        self.timer.timeout.disconnect()
        self.main.deleteLater()
        self.floating.deleteLater()
        self.relay.deleteLater()
        # Dispose widgets while QApplication still exists. Leaving top-level
        # wrappers to Python interpreter teardown can crash Qt on Windows.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def build_desktop(backend_name="demo", *, port=None, controls=None, clock=None, exercise_panel=None):
    # Test injection accepts only the same ordinary application port. Controls are
    # a separate explicitly injected fixture surface, never discovered by views.
    if port is None:
        if backend_name == "demo":
            port = DemoBackend()
            controls = DemoControls(port)
        elif backend_name == "production":
            port = ProductionDisabledBackend()
        else:
            raise ValueError("Unknown backend")
    presenter = Presenter(port, **({"clock": clock} if clock else {}))
    demo_panel = DemoControlPanel(controls) if controls is not None else None
    main = MainWindow(presenter, demo_panel=demo_panel or exercise_panel,
                      panel_button="练习控制" if exercise_panel else "演示控制台",
                      panel_title="FollowMe · 实际 Excel 只读练习" if exercise_panel else "FollowMe · 演示控制台（合成场景）")
    floating = FloatingPanel(presenter, lambda: (main.show(), main.raise_(), main.activateWindow()))
    main.set_floating(floating)
    relay = StateRelay()
    relay.changed.connect(main.render, Qt.ConnectionType.QueuedConnection)
    relay.changed.connect(floating.render, Qt.ConnectionType.QueuedConnection)
    detach = presenter.observe(relay.changed.emit)
    main.render(presenter.state())
    floating.render(presenter.state())
    timer = QTimer(main)
    def pulse():
        presenter.check_health()
        if controls:
            controls.pulse()
        elif callable(getattr(port, "pulse", None)):
            port.pulse()
    timer.timeout.connect(pulse)
    return Desktop(presenter, main, floating, timer, relay, port, detach)
