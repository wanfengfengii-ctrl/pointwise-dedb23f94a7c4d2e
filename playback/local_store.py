import json
import sqlite3
import time
from dataclasses import dataclass

from dispatch.envelopes import (
    DeliveryCue, decode_envelope, decode_load_receipt, encode_envelope, encode_load_receipt,
)
from scripts.segments import AudioSegment, read_milliseconds


@dataclass(frozen=True)
class FirstStart:
    screening: str
    hall: str
    cue: str
    revision: str
    sample: str
    started_ms: int
    receipt_id: str

    def to_receipt(self):
        return {
            'receipt_id': self.receipt_id,
            'screening': self.screening,
            'hall': self.hall,
            'cue': self.cue,
            'revision': self.revision,
            'started_ms': self.started_ms,
        }

    def as_dict(self):
        return {
            'screening': self.screening,
            'hall': self.hall,
            'cue': self.cue,
            'revision': self.revision,
            'sample': self.sample,
            'started_ms': self.started_ms,
            'receipt': self.to_receipt(),
        }


def open_hall_db(database):
    return sqlite3.connect(database, timeout=5, isolation_level=None)


def create_hall_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS hall_configuration (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            hall TEXT NOT NULL,
            anchor_ms INTEGER NOT NULL,
            anchor_monotonic_ns INTEGER NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS loaded_deliveries (
            hall TEXT NOT NULL,
            screening TEXT NOT NULL,
            delivery_id TEXT NOT NULL UNIQUE,
            envelope TEXT NOT NULL,
            receipt TEXT NOT NULL,
            PRIMARY KEY (hall, screening)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS first_starts (
            screening TEXT NOT NULL,
            hall TEXT NOT NULL,
            cue TEXT NOT NULL,
            revision TEXT NOT NULL,
            sample TEXT NOT NULL,
            started_ms INTEGER NOT NULL,
            receipt_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY (screening, hall, cue)
        )
    ''')


def find_effective_cue(db, screening, cue):
    row = db.execute('''
        SELECT revision, sample, duration_ms FROM effective_cues
        WHERE screening = ? AND cue = ?
    ''', (screening, cue)).fetchone()
    return row


def save_effective_cue(db, screening, cue, revision, sample, duration_ms, request_id):
    db.execute('''
        INSERT INTO effective_cues (screening, cue, revision, sample, duration_ms, change_request_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (screening, cue) DO UPDATE SET
            revision = excluded.revision, sample = excluded.sample,
            duration_ms = excluded.duration_ms, change_request_id = excluded.change_request_id
    ''', (screening, cue, revision, sample, duration_ms, request_id))


def delete_effective_cue(db, screening, cue):
    db.execute('DELETE FROM effective_cues WHERE screening = ? AND cue = ?', (screening, cue))


def resolve_hall_anchor(db, hall, anchor_ms=None, anchor_monotonic_ns=None):
    if anchor_ms is not None:
        read_milliseconds(anchor_ms, 'anchor_ms')
    if anchor_monotonic_ns is not None:
        read_milliseconds(anchor_monotonic_ns, 'anchor_monotonic_ns')

    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''
            SELECT hall, anchor_ms, anchor_monotonic_ns FROM hall_configuration WHERE singleton = 1
        ''').fetchone()
        if row is not None:
            saved_hall, saved_ms, saved_ns = row
            if saved_hall != hall:
                raise ValueError('the database belongs to another hall')
            if ((anchor_ms is not None and anchor_ms != saved_ms)
                    or (anchor_monotonic_ns is not None and anchor_monotonic_ns != saved_ns)):
                raise ValueError('the supplied clock anchor differs from the saved anchor')
            return saved_ms, saved_ns

        progress = 0 if anchor_ms is None else anchor_ms
        instant = time.monotonic_ns() if anchor_monotonic_ns is None else anchor_monotonic_ns
        db.execute('INSERT INTO hall_configuration VALUES (1, ?, ?, ?)', (hall, progress, instant))
        return progress, instant


def _decode_loaded(row):
    if row is None:
        return None
    envelope, receipt = row
    return decode_envelope(json.loads(envelope)), decode_load_receipt(json.loads(receipt))


def find_loaded_envelope(db, delivery_id):
    row = db.execute('''
        SELECT envelope, receipt FROM loaded_deliveries WHERE delivery_id = ?
    ''', (delivery_id,)).fetchone()
    return _decode_loaded(row)


def find_screening_load(db, hall, screening):
    row = db.execute('''
        SELECT envelope, receipt FROM loaded_deliveries WHERE hall = ? AND screening = ?
    ''', (hall, screening)).fetchone()
    return _decode_loaded(row)


def persist_loaded_envelope(db, envelope, receipt):
    db.execute('''
        INSERT INTO loaded_deliveries (hall, screening, delivery_id, envelope, receipt)
        VALUES (?, ?, ?, ?, ?)
    ''', (envelope.hall, envelope.screening, envelope.delivery_id,
          json.dumps(encode_envelope(envelope)), json.dumps(encode_load_receipt(receipt))))


def find_loaded_cue(db, hall, screening, cue):
    loaded = find_screening_load(db, hall, screening)
    if loaded is None:
        return None
    envelope, _ = loaded
    item = next((entry for entry in envelope.cues if entry.cue == cue), None)
    if item is None:
        return None
    effective = find_effective_cue(db, screening, cue)
    if effective is None:
        return item
    revision, sample, duration_ms = effective
    return DeliveryCue(item.cue, revision, item.window, AudioSegment(sample, duration_ms))


def find_first_start(db, hall, screening, cue):
    row = db.execute('''
        SELECT screening, hall, cue, revision, sample, started_ms, receipt_id
        FROM first_starts WHERE screening = ? AND hall = ? AND cue = ?
    ''', (screening, hall, cue)).fetchone()
    return None if row is None else FirstStart(*row)


def insert_first_start(db, first):
    db.execute('''
        INSERT INTO first_starts (screening, hall, cue, revision, sample, started_ms, receipt_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (first.screening, first.hall, first.cue, first.revision,
          first.sample, first.started_ms, first.receipt_id))
