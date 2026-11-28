from dataclasses import dataclass

from scripts.segments import AudioSegment, parse_audio_segment


class InvalidScript(ValueError):
    pass


def read_identifier(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a nonempty string')
    value.encode('utf-8')
    return value


def read_fields(data, *fields):
    return tuple(read_identifier(data.get(field), field) for field in fields)


@dataclass(frozen=True)
class RevisionKey:
    program: str
    cue: str
    revision: str

    def as_tuple(self):
        return self.program, self.cue, self.revision


@dataclass(frozen=True)
class ScriptRevision:
    key: RevisionKey
    audio: AudioSegment

    def as_dict(self):
        return {
            'program': self.key.program,
            'cue': self.key.cue,
            'revision': self.key.revision,
            'sample': self.audio.sample,
            'duration_ms': self.audio.duration_ms,
        }


def parse_revision(data):
    if not isinstance(data, dict):
        raise InvalidScript('a revision must be an object')
    try:
        key = RevisionKey(*read_fields(data, 'program', 'cue', 'revision'))
        audio = parse_audio_segment(data)
    except ValueError as error:
        raise InvalidScript(str(error)) from error
    return ScriptRevision(key, audio)
