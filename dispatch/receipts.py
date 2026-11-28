import json
from dataclasses import dataclass

from dispatch.envelopes import (
    DeliveryEnvelope, LoadReceipt, decode_envelope, decode_load_receipt,
    encode_envelope, encode_load_receipt,
)


class LoadReceiptConflict(ValueError):
    pass


@dataclass(frozen=True)
class DeliveryRecord:
    envelope: DeliveryEnvelope
    receipt: LoadReceipt | None = None

    def as_dict(self):
        return {
            'state': 'pending' if self.receipt is None else 'confirmed',
            'envelope': encode_envelope(self.envelope),
            'receipt': None if self.receipt is None else encode_load_receipt(self.receipt),
        }


def create_delivery_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS deliveries (
            screening TEXT NOT NULL,
            hall TEXT NOT NULL,
            delivery_id TEXT NOT NULL UNIQUE,
            envelope TEXT NOT NULL,
            receipt TEXT,
            PRIMARY KEY (screening, hall),
            FOREIGN KEY (screening, hall) REFERENCES hall_timelines(screening, hall)
        )
    ''')


def find_delivery(db, screening, hall):
    row = db.execute('''
        SELECT envelope, receipt FROM deliveries WHERE screening = ? AND hall = ?
    ''', (screening, hall)).fetchone()
    if row is None:
        return None
    envelope, receipt = row
    return DeliveryRecord(
        decode_envelope(json.loads(envelope)),
        None if receipt is None else decode_load_receipt(json.loads(receipt)),
    )


def store_prepared_delivery(db, envelope):
    db.execute('''
        INSERT INTO deliveries (screening, hall, delivery_id, envelope)
        VALUES (?, ?, ?, ?)
    ''', (envelope.screening, envelope.hall, envelope.delivery_id, json.dumps(encode_envelope(envelope))))
    return DeliveryRecord(envelope)


def confirm_delivery(db, envelope, receipt):
    expected = envelope.delivery_id, envelope.screening, envelope.hall
    if (receipt.delivery_id, receipt.screening, receipt.hall) != expected:
        raise LoadReceiptConflict('load receipt does not match the delivery binding')

    with db:
        db.execute('BEGIN IMMEDIATE')
        saved = find_delivery(db, envelope.screening, envelope.hall)
        if saved is None or saved.envelope != envelope:
            raise LoadReceiptConflict('the prepared delivery does not match')
        if saved.receipt is not None:
            return saved
        db.execute('''
            UPDATE deliveries SET receipt = ? WHERE screening = ? AND hall = ?
        ''', (json.dumps(encode_load_receipt(receipt)), envelope.screening, envelope.hall))
        return DeliveryRecord(envelope, receipt)
