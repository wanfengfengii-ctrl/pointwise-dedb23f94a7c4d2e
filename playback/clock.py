import time
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class HallClock:
    anchor_ms: int
    anchor_monotonic_ns: int
    read_monotonic_ns: Callable[[], int] = time.monotonic_ns

    def now_ms(self):
        elapsed_ns = self.read_monotonic_ns() - self.anchor_monotonic_ns
        return self.anchor_ms + elapsed_ns // 1_000_000


def make_hall_clock(anchor_ms, anchor_monotonic_ns, *, read_monotonic_ns=time.monotonic_ns):
    return HallClock(anchor_ms, anchor_monotonic_ns, read_monotonic_ns)
