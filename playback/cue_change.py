from playback.local_store import delete_effective_cue, find_screening_load, save_effective_cue


class ChangeNotFound(ValueError):
    pass


def create_change_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS cue_cuts (
            cut_id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id TEXT NOT NULL,
            screening TEXT NOT NULL,
            cue TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            paused INTEGER NOT NULL DEFAULT 1 CHECK (paused IN (0, 1)),
            UNIQUE (request_id, screening, cue)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS effective_cues (
            screening TEXT NOT NULL,
            cue TEXT NOT NULL,
            revision TEXT NOT NULL,
            sample TEXT NOT NULL,
            duration_ms INTEGER NOT NULL,
            change_request_id TEXT NOT NULL,
            PRIMARY KEY (screening, cue)
        )
    ''')


def _started(db, hall, screening, cue):
    return db.execute('''
        SELECT 1 FROM first_starts WHERE screening = ? AND hall = ? AND cue = ?
    ''', (screening, hall, cue)).fetchone() is not None


def _cut(db, request_id, screening, cue):
    return db.execute('''
        SELECT cut_id, paused FROM cue_cuts
        WHERE request_id = ? AND screening = ? AND cue = ?
    ''', (request_id, screening, cue)).fetchone()


def _has_newer_cut(db, screening, cue, cut_id):
    return db.execute('''
        SELECT 1 FROM cue_cuts WHERE screening = ? AND cue = ? AND cut_id > ? LIMIT 1
    ''', (screening, cue, cut_id)).fetchone() is not None


def _end_all_cuts(db, screening, cue):
    db.execute('UPDATE cue_cuts SET paused = 0 WHERE screening = ? AND cue = ?', (screening, cue))


def _require_loaded(db, hall, screening, cue):
    loaded = find_screening_load(db, hall, screening)
    if loaded is None:
        raise ChangeNotFound('no delivery is loaded for this screening')
    envelope, _ = loaded
    if not any(item.cue == cue for item in envelope.cues):
        raise ChangeNotFound('the cue is not loaded in this hall')


def started_revision(db, hall, screening, cue):
    row = db.execute('''
        SELECT revision FROM first_starts WHERE screening = ? AND hall = ? AND cue = ?
    ''', (screening, hall, cue)).fetchone()
    return None if row is None else row[0]


def prepare_cut(db, hall, screening, cue, request_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        _require_loaded(db, hall, screening, cue)
        cut = _cut(db, request_id, screening, cue)
        if cut is None:
            envelope, _ = find_screening_load(db, hall, screening)
            db.execute('''
                INSERT INTO cue_cuts (request_id, screening, cue, delivery_id, paused)
                VALUES (?, ?, ?, ?, ?)
            ''', (request_id, screening, cue, envelope.delivery_id,
                  0 if _started(db, hall, screening, cue) else 1))
            cut = _cut(db, request_id, screening, cue)
        if _started(db, hall, screening, cue) or not cut[1]:
            return {'state': 'started', 'revision': started_revision(db, hall, screening, cue)}
        return {'state': 'paused'}


def is_paused(db, hall, screening, cue):
    return db.execute('''
        SELECT 1 FROM cue_cuts WHERE screening = ? AND cue = ? AND paused = 1 LIMIT 1
    ''', (screening, cue)).fetchone() is not None


def note_first_start(db, screening, cue):
    _end_all_cuts(db, screening, cue)


def finalize_cut(db, hall, screening, cue, request_id, state, revision, sample, duration_ms):
    with db:
        db.execute('BEGIN IMMEDIATE')
        loaded = find_screening_load(db, hall, screening)
        if loaded is None:
            raise ChangeNotFound('no delivery is loaded for this screening')
        envelope, _ = loaded
        original = next((item for item in envelope.cues if item.cue == cue), None)
        if original is None:
            raise ChangeNotFound('the cue is not loaded in this hall')
        cut = _cut(db, request_id, screening, cue)
        if cut is None:
            return {'state': 'unknown'}
        cut_id = cut[0]
        if _started(db, hall, screening, cue):
            _end_all_cuts(db, screening, cue)
            return {'state': 'started', 'revision': started_revision(db, hall, screening, cue)}
        if _has_newer_cut(db, screening, cue, cut_id):
            db.execute('UPDATE cue_cuts SET paused = 0 WHERE cut_id = ?', (cut_id,))
            return {'state': state}
        if revision == original.revision:
            delete_effective_cue(db, screening, cue)
        else:
            save_effective_cue(db, screening, cue, revision, sample, duration_ms, request_id)
        _end_all_cuts(db, screening, cue)
        return {'state': state}
