from dataclasses import dataclass

from schedule.windows import Window, validate_hall_windows
from scripts.revisions import read_fields
from scripts.segments import AudioSegment, parse_audio_segment


@dataclass(frozen=True)
class DeliveryCue:
    cue: str
    revision: str
    window: Window
    audio: AudioSegment


@dataclass(frozen=True)
class DeliveryEnvelope:
    delivery_id: str
    screening: str
    hall: str
    program: str
    cues: tuple[DeliveryCue, ...]


@dataclass(frozen=True)
class LoadReceipt:
    load_id: str
    delivery_id: str
    screening: str
    hall: str


def _require_keys(value, keys):
    if not isinstance(value, dict) or value.keys() != set(keys):
        raise ValueError(f'expected object with fields {", ".join(keys)}')


def encode_envelope(envelope):
    return {
        'delivery_id': envelope.delivery_id,
        'screening': envelope.screening,
        'hall': envelope.hall,
        'program': envelope.program,
        'cues': [
            {
                'cue': item.cue,
                'revision': item.revision,
                'start_ms': item.window.start_ms,
                'end_ms': item.window.end_ms,
                'sample': item.audio.sample,
                'duration_ms': item.audio.duration_ms,
            }
            for item in envelope.cues
        ],
    }


def decode_envelope(data):
    _require_keys(data, ('delivery_id', 'screening', 'hall', 'program', 'cues'))
    delivery_id, screening, hall, program = read_fields(data, 'delivery_id', 'screening', 'hall', 'program')
    items = data['cues']
    if not isinstance(items, list) or not items:
        raise ValueError('cues must be a nonempty array')
    cues = []
    seen = set()
    for item in items:
        _require_keys(item, ('cue', 'revision', 'start_ms', 'end_ms', 'sample', 'duration_ms'))
        cue, revision = read_fields(item, 'cue', 'revision')
        if cue in seen:
            raise ValueError(f'duplicate delivery cue {cue}')
        seen.add(cue)
        window = Window(item['start_ms'], item['end_ms'])
        cues.append(DeliveryCue(cue, revision, window, parse_audio_segment(item)))
    validate_hall_windows((item.cue, item.window, item.audio.duration_ms) for item in cues)
    return DeliveryEnvelope(delivery_id, screening, hall, program, tuple(cues))


def encode_load_receipt(receipt):
    return {
        'load_id': receipt.load_id,
        'delivery_id': receipt.delivery_id,
        'screening': receipt.screening,
        'hall': receipt.hall,
    }


def decode_load_receipt(data):
    fields = ('load_id', 'delivery_id', 'screening', 'hall')
    _require_keys(data, fields)
    return LoadReceipt(*read_fields(data, *fields))
