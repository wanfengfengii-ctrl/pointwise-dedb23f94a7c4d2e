from dataclasses import dataclass

from schedule.timeline import HallTimeline
from schedule.windows import Window
from scripts.revisions import RevisionKey


@dataclass(frozen=True)
class PlannedCue:
    hall: str
    key: RevisionKey
    window: Window
    duration_ms: int

    def as_dict(self):
        return {
            'hall': self.hall,
            'cue': self.key.cue,
            'revision': self.key.revision,
            'start_ms': self.window.start_ms,
            'end_ms': self.window.end_ms,
            'duration_ms': self.duration_ms,
        }


@dataclass(frozen=True)
class Screening:
    screening: str
    program: str
    halls: tuple[HallTimeline, ...]
    cues: tuple[PlannedCue, ...]

    def as_dict(self):
        return {
            'screening': self.screening,
            'program': self.program,
            'halls': {timeline.hall: timeline.program_start_ms for timeline in self.halls},
            'cues': [cue.as_dict() for cue in self.cues],
        }


def create_screening_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS screenings (
            screening TEXT PRIMARY KEY NOT NULL,
            program TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS hall_timelines (
            screening TEXT NOT NULL REFERENCES screenings(screening),
            hall TEXT NOT NULL,
            program_start_ms INTEGER NOT NULL,
            PRIMARY KEY (screening, hall)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS planned_cues (
            screening TEXT NOT NULL,
            hall TEXT NOT NULL,
            cue TEXT NOT NULL,
            revision TEXT NOT NULL,
            start_ms INTEGER NOT NULL,
            end_ms INTEGER NOT NULL,
            duration_ms INTEGER NOT NULL,
            PRIMARY KEY (screening, hall, cue),
            FOREIGN KEY (screening, hall) REFERENCES hall_timelines(screening, hall)
        )
    ''')


def find_screening(db, screening):
    header = db.execute('SELECT program FROM screenings WHERE screening = ?', (screening,)).fetchone()
    if header is None:
        return None
    program, = header
    halls = tuple(HallTimeline(*row) for row in db.execute('''
        SELECT hall, program_start_ms FROM hall_timelines
        WHERE screening = ? ORDER BY hall
    ''', (screening,)))
    cues = tuple(
        PlannedCue(hall, RevisionKey(program, cue, revision), Window(start, end), duration)
        for hall, cue, revision, start, end, duration in db.execute('''
            SELECT hall, cue, revision, start_ms, end_ms, duration_ms FROM planned_cues
            WHERE screening = ? ORDER BY hall, start_ms, cue
        ''', (screening,))
    )
    return Screening(screening, program, halls, cues)


def save_frozen_screening(db, screening):
    db.execute('INSERT INTO screenings VALUES (?, ?)', (screening.screening, screening.program))
    db.executemany('INSERT INTO hall_timelines VALUES (?, ?, ?)', (
        (screening.screening, timeline.hall, timeline.program_start_ms)
        for timeline in screening.halls
    ))
    db.executemany('INSERT INTO planned_cues VALUES (?, ?, ?, ?, ?, ?, ?)', (
        (screening.screening, item.hall, item.key.cue, item.key.revision,
         item.window.start_ms, item.window.end_ms, item.duration_ms)
        for item in screening.cues
    ))
