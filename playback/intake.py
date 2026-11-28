from uuid import uuid4

from dispatch.envelopes import LoadReceipt
from playback.local_store import find_loaded_envelope, find_screening_load, persist_loaded_envelope


class LoadConflict(ValueError):
    pass


def load_delivery(db, hall, envelope):
    if envelope.hall != hall:
        raise LoadConflict('delivery is addressed to another hall')
    with db:
        db.execute('BEGIN IMMEDIATE')
        loaded = find_loaded_envelope(db, envelope.delivery_id)
        if loaded is not None:
            original, receipt = loaded
            if original == envelope:
                return receipt
            raise LoadConflict('delivery identifier is already bound to different content')
        if find_screening_load(db, hall, envelope.screening) is not None:
            raise LoadConflict('a different delivery is already loaded for this screening')

        receipt = LoadReceipt(uuid4().hex, envelope.delivery_id, envelope.screening, hall)
        persist_loaded_envelope(db, envelope, receipt)
        return receipt
