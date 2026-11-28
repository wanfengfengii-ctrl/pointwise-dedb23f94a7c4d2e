from dispatch.cues import effective_audio
from reconcile.history import FirstEvidence, find_evidence, find_evidence_by_receipt, insert_evidence
from reconcile.readback import UnknownScreening
from schedule.screenings import find_screening
from scripts.revisions import read_fields
from scripts.segments import read_milliseconds


class EvidenceConflict(ValueError):
    pass


def _parse_evidence(data):
    fields = ('screening', 'hall', 'cue', 'revision')
    binding = read_fields(data, *fields)
    receipt = data.get('receipt')
    if not isinstance(receipt, dict):
        raise EvidenceConflict('a first start receipt is required')
    try:
        receipt_binding = read_fields(receipt, *fields)
        receipt_id, = read_fields(receipt, 'receipt_id')
        started_ms = read_milliseconds(receipt.get('started_ms'), 'started_ms')
        if 'started_ms' in data:
            outer_time = read_milliseconds(data['started_ms'], 'started_ms')
            if outer_time != started_ms:
                raise ValueError('reported time differs from the receipt')
    except ValueError as error:
        raise EvidenceConflict(str(error)) from error
    if receipt_binding != binding:
        raise EvidenceConflict('reported binding differs from the receipt')
    return FirstEvidence(*binding, started_ms, receipt_id)


def submit_receipt(db, data):
    proposed = _parse_evidence(data)
    with db:
        db.execute('BEGIN IMMEDIATE')
        screening = find_screening(db, proposed.screening)
        if screening is None:
            raise UnknownScreening('unknown screening')
        plan = next((
            item for item in screening.cues
            if item.hall == proposed.hall and item.key.cue == proposed.cue
        ), None)
        if plan is None:
            raise EvidenceConflict('receipt does not match a frozen hall cue')

        effective = effective_audio(db, proposed.screening, proposed.cue)
        if effective is None or effective[0] != proposed.revision:
            raise EvidenceConflict('receipt does not match the effective revision')
        duration = effective[1].duration_ms
        if (proposed.started_ms < plan.window.start_ms
                or proposed.started_ms + duration > plan.window.end_ms):
            raise EvidenceConflict('receipt time is outside the feasible frozen window')

        saved = find_evidence(db, proposed.screening, proposed.hall, proposed.cue)
        if saved is not None:
            if saved != proposed:
                raise EvidenceConflict('a different first receipt is already saved for this cue')
            return saved
        if find_evidence_by_receipt(db, proposed.receipt_id) is not None:
            raise EvidenceConflict('the receipt identifier is already bound to another cue')

        insert_evidence(db, proposed)
        return proposed
