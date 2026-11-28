from dataclasses import dataclass

from dispatch.cue_transport import HallChangeConflict, HallChangeUnknown, HallUnavailable, call_hall
from dispatch.receipts import find_delivery
from schedule.screenings import find_screening
from schedule.timeline import HALLS
from scripts.catalog import find_revision
from scripts.revisions import RevisionKey, read_fields


class UnknownChangeTarget(ValueError):
    pass


class UnknownChangeRequest(ValueError):
    pass


class ChangeParameterConflict(ValueError):
    pass


class ChangeBusy(ValueError):
    pass


class ChangeBindingConflict(ValueError):
    pass


class StaleChangeRevision(ValueError):
    pass


class NewRevisionTooLong(ValueError):
    pass


class DeliveryNotLoaded(ValueError):
    pass


@dataclass(frozen=True)
class CueChange:
    request_id: str
    screening: str
    cue: str
    expected_revision: str
    new_revision: str
    state: str
    effective_revision: str | None

    def as_dict(self):
        return {
            'request_id': self.request_id,
            'screening': self.screening,
            'cue': self.cue,
            'expected_revision': self.expected_revision,
            'new_revision': self.new_revision,
            'state': self.state,
            'effective_revision': self.effective_revision,
        }


_CHANGE_COLUMNS = 'request_id, screening, cue, expected_revision, new_revision, state, effective_revision'


def create_change_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS cue_changes (
            request_id TEXT PRIMARY KEY NOT NULL,
            screening TEXT NOT NULL,
            cue TEXT NOT NULL,
            expected_revision TEXT NOT NULL,
            new_revision TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'applied', 'rejected')),
            effective_revision TEXT
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS cue_changes_one_pending
        ON cue_changes (screening, cue) WHERE state = 'pending'
    ''')


def _row(row):
    return None if row is None else CueChange(*row)


def find_change(db, request_id):
    return _row(db.execute(
        f'SELECT {_CHANGE_COLUMNS} FROM cue_changes WHERE request_id = ?',
        (request_id,),
    ).fetchone())


def find_pending_change(db, screening, cue):
    return _row(db.execute(
        f'''SELECT {_CHANGE_COLUMNS} FROM cue_changes
            WHERE screening = ? AND cue = ? AND state = 'pending' ''',
        (screening, cue),
    ).fetchone())


def latest_applied_change(db, screening, cue):
    return _row(db.execute(
        f'''SELECT {_CHANGE_COLUMNS} FROM cue_changes
            WHERE screening = ? AND cue = ? AND state = 'applied'
            ORDER BY rowid DESC LIMIT 1''',
        (screening, cue),
    ).fetchone())


def _plan(db, screening, cue):
    screening_row = find_screening(db, screening)
    if screening_row is None:
        raise UnknownChangeTarget('unknown screening')
    plan = next((item for item in screening_row.cues
                 if item.hall == HALLS[0] and item.key.cue == cue), None)
    if plan is None:
        raise UnknownChangeTarget('unknown cue for this screening')
    return screening_row, plan


def effective_revision(db, screening, cue):
    applied = latest_applied_change(db, screening, cue)
    if applied is not None:
        return applied.effective_revision
    _, plan = _plan(db, screening, cue)
    return plan.key.revision


def _audio(db, screening, cue, revision):
    _, plan = _plan(db, screening, cue)
    found = find_revision(db, RevisionKey(plan.key.program, cue, revision))
    return None if found is None else found.audio


def effective_audio(db, screening, cue):
    """Return (revision, audio) of the revision the halls currently own for this cue."""
    revision = effective_revision(db, screening, cue)
    audio = _audio(db, screening, cue, revision)
    return None if audio is None else (revision, audio)


def _insert(db, change):
    db.execute(f'INSERT INTO cue_changes ({_CHANGE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)',
               (change.request_id, change.screening, change.cue, change.expected_revision,
                change.new_revision, change.state, change.effective_revision))


def _set_state(db, request_id, state, effective):
    db.execute('''
        UPDATE cue_changes SET state = ?, effective_revision = ?
        WHERE request_id = ? AND state = 'pending'
    ''', (state, effective, request_id))


def register_change(db, data):
    fields = ('request_id', 'screening', 'cue', 'expected_revision', 'new_revision')
    request_id, screening, cue, expected_revision, new_revision = read_fields(data, *fields)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_change(db, request_id)
        if existing is not None:
            if (existing.screening, existing.cue, existing.expected_revision,
                    existing.new_revision) != (screening, cue, expected_revision, new_revision):
                raise ChangeParameterConflict('the request identifier is bound to a different request')
            return existing

        if expected_revision == new_revision:
            raise ValueError('the expected and new revisions must differ')
        screening_row, plan = _plan(db, screening, cue)
        if find_pending_change(db, screening, cue) is not None:
            raise ChangeBusy('another cue change is already in progress for this cue')
        if expected_revision != effective_revision(db, screening, cue):
            raise StaleChangeRevision('the expected revision is not the current effective revision')
        audio = _audio(db, screening, cue, new_revision)
        if audio is None:
            raise UnknownChangeTarget('the new revision is not registered for this cue')
        if any(item.key.cue == cue and audio.duration_ms > item.window.duration_ms
               for item in screening_row.cues):
            raise NewRevisionTooLong('the new revision does not fit the original hall window')
        for hall in HALLS:
            record = find_delivery(db, screening, hall)
            if record is None or record.receipt is None:
                raise DeliveryNotLoaded('both halls must have confirmed the pre-delivery')

        change = CueChange(request_id, screening, cue, expected_revision, new_revision, 'pending', None)
        _insert(db, change)
        return change


def _prepare_hall(hall_urls, hall, change, timeout):
    try:
        answer = call_hall(hall_urls[hall], 'prepare', {
            'request_id': change.request_id,
            'screening': change.screening,
            'cue': change.cue,
        }, timeout=timeout)
    except HallUnavailable:
        return {'state': 'unreachable'}
    except HallChangeConflict as error:
        raise ChangeBindingConflict(str(error)) from error
    except HallChangeUnknown as error:
        raise DeliveryNotLoaded('a hall has not loaded the pre-delivery') from error
    state = answer.get('state')
    if state in ('started', 'paused'):
        return answer
    return {'state': 'unreachable'}


def _finalize_hall(hall_urls, hall, change, revision, audio, timeout):
    try:
        answer = call_hall(hall_urls[hall], 'finalize', {
            'request_id': change.request_id,
            'screening': change.screening,
            'cue': change.cue,
            'state': change.state,
            'revision': revision,
            'sample': audio.sample,
            'duration_ms': audio.duration_ms,
        }, timeout=timeout)
    except (HallUnavailable, HallChangeConflict, HallChangeUnknown):
        return None
    return answer


def _is_latest_change(db, change):
    row = db.execute('''
        SELECT rowid FROM cue_changes WHERE request_id = ?
    ''', (change.request_id,)).fetchone()
    if row is None:
        return False
    later = db.execute('''
        SELECT 1 FROM cue_changes
        WHERE screening = ? AND cue = ? AND rowid > ? LIMIT 1
    ''', (change.screening, change.cue, row[0])).fetchone()
    return later is None


def _force_state(db, request_id, state, effective):
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''
            UPDATE cue_changes SET state = ?, effective_revision = ? WHERE request_id = ?
        ''', (state, effective, request_id))


def _settle(db, change, hall_urls, timeout):
    if change.state not in ('applied', 'rejected'):
        return find_change(db, change.request_id)
    if not _is_latest_change(db, change):
        # A later request for this cue already owns the halls; never roll them back.
        return find_change(db, change.request_id)
    revision = change.effective_revision
    audio = _audio(db, change.screening, change.cue, revision)
    if audio is None:
        raise UnknownChangeTarget('the effective revision is no longer available')
    outcomes = {hall: _finalize_hall(hall_urls, hall, change, revision, audio, timeout) for hall in HALLS}
    if change.state == 'applied' and any(
            outcome is not None and outcome.get('state') == 'started'
            and outcome.get('revision') != revision
            for outcome in outcomes.values()):
        # A hall actually started the old script during the hand-off, so the
        # switch must be turned back into a rejection for both halls.
        _force_state(db, change.request_id, 'rejected', change.expected_revision)
        change = find_change(db, change.request_id)
        old_audio = _audio(db, change.screening, change.cue, change.expected_revision)
        for hall in HALLS:
            _finalize_hall(hall_urls, hall, change, change.expected_revision, old_audio, timeout)
    return find_change(db, change.request_id)


def drive_change(db, request_id, hall_urls, *, timeout=3):
    change = find_change(db, request_id)
    if change is None:
        raise UnknownChangeRequest('unknown cue change request')
    if change.state in ('applied', 'rejected'):
        return _settle(db, change, hall_urls, timeout)

    reported = db.execute('''
        SELECT 1 FROM first_evidence WHERE screening = ? AND cue = ?
    ''', (change.screening, change.cue)).fetchone() is not None
    if reported:
        state, effective = 'rejected', change.expected_revision
    else:
        # Ask both halls whether they have started the old script. Only two
        # recorded pauses allow the shared switch; any error leaves it pending.
        outcomes = {hall: _prepare_hall(hall_urls, hall, change, timeout) for hall in HALLS}
        if any(outcome.get('state') == 'started' for outcome in outcomes.values()):
            state, effective = 'rejected', change.expected_revision
        elif all(outcome.get('state') == 'paused' for outcome in outcomes.values()):
            state, effective = 'applied', change.new_revision
        else:
            return find_change(db, request_id)

    with db:
        db.execute('BEGIN IMMEDIATE')
        _set_state(db, request_id, state, effective)
    change = find_change(db, request_id)
    return _settle(db, change, hall_urls, timeout)


def submit_change(db, data, hall_urls, *, timeout=3):
    change = register_change(db, data)
    return drive_change(db, change.request_id, hall_urls, timeout=timeout)


def read_change(db, request_id):
    change = find_change(db, request_id)
    if change is None:
        raise UnknownChangeRequest('unknown cue change request')
    return change
