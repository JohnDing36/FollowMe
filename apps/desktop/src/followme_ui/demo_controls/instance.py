"""Local DEMO process lock, unrelated to product tasks or authorization."""
from pathlib import Path

from PySide6.QtCore import QLockFile


class DemoInstanceGuard:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(path))
        self._lock.setStaleLockTime(0)

    def acquire(self):
        return self._lock.tryLock(0)

    def release(self):
        if self._lock.isLocked():
            self._lock.unlock()
