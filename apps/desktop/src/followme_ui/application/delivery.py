"""Transport freshness is a presentation concern, never authorization truth."""
from dataclasses import dataclass
from time import monotonic
from typing import Callable


@dataclass
class DeliveryHealth:
    clock: Callable[[], float] = monotonic
    max_projection_age: float = 5.0
    last_projection: float | None = None
    last_heartbeat: float | None = None

    def projection_received(self):
        self.last_projection = self.clock()
        self.last_heartbeat = self.clock()

    def heartbeat_received(self):
        self.last_heartbeat = self.clock()

    def projection_is_stale(self) -> bool:
        return (self.last_projection is None or
                self.clock() - self.last_projection >= self.max_projection_age)
