from dataclasses import dataclass

from scripts.segments import read_milliseconds


class InvalidWindow(ValueError):
    pass


@dataclass(frozen=True)
class Window:
    start_ms: int
    end_ms: int

    def __post_init__(self):
        try:
            read_milliseconds(self.start_ms, 'start_ms')
            read_milliseconds(self.end_ms, 'end_ms')
        except ValueError as error:
            raise InvalidWindow(str(error)) from error
        if self.end_ms <= self.start_ms:
            raise InvalidWindow('a window must end after it starts')

    @property
    def duration_ms(self):
        return self.end_ms - self.start_ms


def validate_hall_windows(cues):
    ordered = sorted(cues, key=lambda item: (item[1].start_ms, item[1].end_ms, item[0]))
    previous_end = None
    for cue, window, duration_ms in ordered:
        if previous_end is not None and window.start_ms < previous_end:
            raise InvalidWindow(f'cue {cue} overlaps the preceding window')
        if duration_ms > window.duration_ms:
            raise InvalidWindow(f'cue {cue} does not fit its window')
        previous_end = window.end_ms
