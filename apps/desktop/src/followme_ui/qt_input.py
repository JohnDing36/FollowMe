"""Small input helpers shared by the real chat surfaces."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit


class TaskGoalEdit(QPlainTextEdit):
    """Multiline task composer with the same plain-text interface as the scope fields."""

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        self.setPlainText(text)


class ImeSafeLineEdit(QLineEdit):
    """Do not treat Enter as send while an IME preedit is active.

    This is a best-effort guard for the common Chinese IME composition path.
    It does not change the text or any task/permission behavior.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ime_composing = False

    def inputMethodEvent(self, event):
        self._ime_composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._ime_composing:
            event.ignore()
            return
        super().keyPressEvent(event)
