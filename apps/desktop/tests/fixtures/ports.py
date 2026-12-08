from concurrent.futures import Future
from dataclasses import dataclass

from followme_ui.application.dto import CommandProgressView
from followme_ui.backends.demo import DemoBackend, DemoControls


@dataclass
class ManualClock:
    value: float = 0

    def __call__(self):
        return self.value


class Harness:
    def __init__(self):
        self.clock = ManualClock()
        self.backend = DemoBackend(clock=self.clock)
        self.controls = DemoControls(self.backend)
        self.external_owner = False

    def __enter__(self):
        self.backend.open().result(5)
        return self

    def __exit__(self, *args):
        if not self.external_owner:
            self.backend.close().result(5)
            self.backend.shutdown()

    def snapshot(self):
        return self.backend.get_snapshot().result(5)

    def scene(self, scene, task_id=None):
        self.controls.apply(scene, task_id).result(5)

    def advance(self, seconds):
        self.clock.value += seconds
        self.controls.pulse().result(5)


def ready(value=None):
    future = Future()
    future.set_result(value)
    return future


class ReplayPort:
    """Adversarial delivery fixture; not a production backend integration."""
    def __init__(self):
        self.listeners = []
        self.snapshots = []
        self.submissions = []
        self.queries = []

    def open(self):
        return ready()

    def subscribe(self, callback, after_cursor=None):
        self.listeners.append(callback)
        return lambda: self.listeners.remove(callback)

    def get_snapshot(self):
        future = Future()
        self.snapshots.append(future)
        return future

    def submit(self, command):
        future = Future()
        self.submissions.append((command, future))
        return future

    def query_command(self, command_id):
        self.queries.append(command_id)
        return ready(CommandProgressView(client_command_id=command_id, operation_id=None,
            status="UNKNOWN", reason_code="COMMAND_OUTCOME_UNKNOWN"))

    def close(self):
        return ready()

    def emit(self, event):
        for callback in tuple(self.listeners):
            callback(event)
