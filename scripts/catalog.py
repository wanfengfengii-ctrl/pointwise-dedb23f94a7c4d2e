from scripts.revisions import ScriptRevision
from scripts.segments import AudioSegment


def create_catalog_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS script_revisions (
            program TEXT NOT NULL,
            cue TEXT NOT NULL,
            revision TEXT NOT NULL,
            sample TEXT NOT NULL,
            duration_ms INTEGER NOT NULL CHECK (duration_ms > 0),
            PRIMARY KEY (program, cue, revision)
        )
    ''')


def find_revision(db, key):
    row = db.execute('''
        SELECT sample, duration_ms FROM script_revisions
        WHERE program = ? AND cue = ? AND revision = ?
    ''', key.as_tuple()).fetchone()
    if row is None:
        return None
    return ScriptRevision(key, AudioSegment(*row))


def insert_revision_if_missing(db, revision):
    db.execute('''
        INSERT INTO script_revisions (program, cue, revision, sample, duration_ms)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (program, cue, revision) DO NOTHING
    ''', (*revision.key.as_tuple(), revision.audio.sample, revision.audio.duration_ms))
