from dataclasses import dataclass

from schedule.windows import Window
from scripts.segments import read_milliseconds


HALLS = ('A', 'B')


@dataclass(frozen=True)
class HallTimeline:
    hall: str
    program_start_ms: int

    def __post_init__(self):
        if self.hall not in HALLS:
            raise ValueError('unknown hall')
        read_milliseconds(self.program_start_ms, 'program_start_ms')


def translate_slot(timeline, slot):
    return Window(
        timeline.program_start_ms + slot.start_ms,
        timeline.program_start_ms + slot.end_ms,
    )
