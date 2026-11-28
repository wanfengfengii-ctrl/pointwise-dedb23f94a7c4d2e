from dataclasses import dataclass


@dataclass(frozen=True)
class FirstEvidence:
    screening: str
    hall: str
    cue: str
    revision: str
    started_ms: int
    receipt_id: str

    def as_dict(self):
        return {
            'screening': self.screening,
            'hall': self.hall,
            'cue': self.cue,
            'revision': self.revision,
            'started_ms': self.started_ms,
            'receipt_id': self.receipt_id,
        }


def create_evidence_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS first_evidence (
            screening TEXT NOT NULL,
            hall TEXT NOT NULL,
            cue TEXT NOT NULL,
            revision TEXT NOT NULL,
            started_ms INTEGER NOT NULL,
            receipt_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY (screening, hall, cue),
            FOREIGN KEY (screening, hall, cue) REFERENCES planned_cues(screening, hall, cue)
        )
    ''')


_EVIDENCE_COLUMNS = 'screening, hall, cue, revision, started_ms, receipt_id'


def find_evidence(db, screening, hall, cue):
    row = db.execute(f'''
        SELECT {_EVIDENCE_COLUMNS} FROM first_evidence WHERE screening = ? AND hall = ? AND cue = ?
    ''', (screening, hall, cue)).fetchone()
    return None if row is None else FirstEvidence(*row)


def find_evidence_by_receipt(db, receipt_id):
    row = db.execute(f'''
        SELECT {_EVIDENCE_COLUMNS} FROM first_evidence WHERE receipt_id = ?
    ''', (receipt_id,)).fetchone()
    return None if row is None else FirstEvidence(*row)


def list_evidence(db, screening):
    rows = db.execute(f'''
        SELECT {_EVIDENCE_COLUMNS} FROM first_evidence WHERE screening = ? ORDER BY hall, cue
    ''', (screening,))
    return tuple(FirstEvidence(*row) for row in rows)


def insert_evidence(db, evidence):
    db.execute(f'''
        INSERT INTO first_evidence ({_EVIDENCE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)
    ''', (evidence.screening, evidence.hall, evidence.cue, evidence.revision,
          evidence.started_ms, evidence.receipt_id))
