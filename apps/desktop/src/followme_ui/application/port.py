"""Framework independent asynchronous presentation boundary."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import RLock
from typing import Callable, Protocol, TypeVar

from .dto import CommandProgressView, CommandReceipt, UiCommand, UiEvent, UiSnapshot

Detach = Callable[[], None]
T = TypeVar("T")


class UiApplicationPort(Protocol):
    def open(self) -> Future[None]: ...
    def get_snapshot(self) -> Future[UiSnapshot]: ...
    def subscribe(self, callback: Callable[[UiEvent], None], after_cursor: int | None = None) -> Detach: ...
    def submit(self, command: UiCommand) -> Future[CommandReceipt]: ...
    def query_command(self, command_id: str) -> Future[CommandProgressView]: ...
    def close(self) -> Future[None]: ...


class SerialDelivery:
    """Local asynchronous delivery plumbing; contains no business rules."""

    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="followme-ui-port")
        self._subscriber_lock = RLock()
        self._subscribers: list[Callable[[UiEvent], None]] = []

    def _schedule(self, callback: Callable[[], T]) -> Future[T]:
        return self._executor.submit(callback)

    def subscribe(self, callback, after_cursor=None):
        # This local port has no replay log. Consumers subscribe before snapshot;
        # sequence gaps always require a fresh projection.
        with self._subscriber_lock:
            self._subscribers.append(callback)

        def detach():
            with self._subscriber_lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return detach

    def _deliver(self, event: UiEvent):
        with self._subscriber_lock:
            callbacks = tuple(self._subscribers)
        for callback in callbacks:
            try:
                callback(event)
            except Exception:
                # A broken view must not roll back a backend transition.
                continue

    def _close_delivery(self):
        with self._subscriber_lock:
            self._subscribers.clear()

    def shutdown(self):
        """Composition-root cleanup after close; never a task/permission action."""
        self._executor.shutdown(wait=True, cancel_futures=True)
