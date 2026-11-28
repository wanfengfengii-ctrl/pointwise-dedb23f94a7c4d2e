from uuid import uuid4

from dispatch.envelopes import DeliveryCue, DeliveryEnvelope
from dispatch.receipts import find_delivery, store_prepared_delivery
from schedule.screenings import find_screening
from scripts.catalog import find_revision


class UnknownDeliveryTarget(ValueError):
    pass


class MissingDeliveryScript(ValueError):
    pass


def prepare_delivery(db, screening_id, hall):
    with db:
        db.execute('BEGIN IMMEDIATE')
        saved = find_delivery(db, screening_id, hall)
        if saved is not None:
            return saved
        screening = find_screening(db, screening_id)
        if screening is None or hall not in {timeline.hall for timeline in screening.halls}:
            raise UnknownDeliveryTarget('unknown screening or hall')

        cues = []
        for planned in screening.cues:
            if planned.hall != hall:
                continue
            revision = find_revision(db, planned.key)
            if revision is None:
                raise MissingDeliveryScript(f'frozen revision for {planned.key.cue} is unavailable')
            cues.append(DeliveryCue(planned.key.cue, planned.key.revision, planned.window, revision.audio))

        envelope = DeliveryEnvelope(uuid4().hex, screening_id, hall, screening.program, tuple(cues))
        return store_prepared_delivery(db, envelope)
