import sqlite3
from contextlib import closing

from dispatch.cues import create_change_schema
from dispatch.receipts import create_delivery_schema
from reconcile.history import create_evidence_schema
from schedule.screenings import create_screening_schema
from scripts.catalog import create_catalog_schema


def open_control_db(database):
    db = sqlite3.connect(database, timeout=5, isolation_level=None)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_control_schema(database):
    with closing(open_control_db(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        create_catalog_schema(db)
        create_screening_schema(db)
        create_delivery_schema(db)
        create_evidence_schema(db)
        create_change_schema(db)
