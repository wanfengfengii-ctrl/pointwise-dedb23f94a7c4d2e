from dataclasses import dataclass


MAX_MILLISECONDS = (1 << 63) - 1


def read_milliseconds(value, field, *, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_MILLISECONDS:
        raise ValueError(f'{field} must be an integer in [{minimum}, {MAX_MILLISECONDS}]')
    return value


@dataclass(frozen=True)
class AudioSegment:
    sample: str
    duration_ms: int


def parse_audio_segment(data):
    sample = data.get('sample')
    if not isinstance(sample, str) or not sample.strip():
        raise ValueError('sample must be a nonempty string')
    sample.encode('utf-8')
    duration = read_milliseconds(data.get('duration_ms'), 'duration_ms', minimum=1)
    return AudioSegment(sample, duration)
