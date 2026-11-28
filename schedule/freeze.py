from schedule.screenings import PlannedCue, Screening, find_screening, save_frozen_screening
from schedule.timeline import HALLS, HallTimeline, translate_slot
from schedule.windows import InvalidWindow, Window, validate_hall_windows
from scripts.catalog import find_revision
from scripts.revisions import RevisionKey, read_fields


class UnknownScript(ValueError):
    pass


class ScreeningAlreadyFrozen(ValueError):
    pass


def _parse_slots(program, items):
    if not isinstance(items, list) or not items:
        raise InvalidWindow('slots must be a nonempty array')
    slots = []
    cue_names = set()
    for item in items:
        if not isinstance(item, dict):
            raise InvalidWindow('each slot must be an object')
        cue, revision = read_fields(item, 'cue', 'revision')
        if cue in cue_names:
            raise InvalidWindow(f'duplicate slot for cue {cue}')
        cue_names.add(cue)
        slots.append((RevisionKey(program, cue, revision), Window(item.get('start_ms'), item.get('end_ms'))))
    return slots


def freeze_screening(db, data):
    screening_id, program = read_fields(data, 'screening', 'program')
    starts = data.get('halls')
    if not isinstance(starts, dict) or set(starts) != set(HALLS):
        raise ValueError('halls must provide the program starts for A and B')
    timelines = tuple(HallTimeline(hall, starts[hall]) for hall in HALLS)
    slots = _parse_slots(program, data.get('slots'))

    with db:
        db.execute('BEGIN IMMEDIATE')
        if find_screening(db, screening_id) is not None:
            raise ScreeningAlreadyFrozen('the screening is already frozen')

        resolved = []
        for key, slot in slots:
            revision = find_revision(db, key)
            if revision is None:
                raise UnknownScript(f'unknown revision for {key.program}/{key.cue}/{key.revision}')
            resolved.append((revision, slot))

        planned = []
        for timeline in timelines:
            hall_cues = [
                PlannedCue(timeline.hall, revision.key, translate_slot(timeline, slot), revision.audio.duration_ms)
                for revision, slot in resolved
            ]
            validate_hall_windows((item.key.cue, item.window, item.duration_ms) for item in hall_cues)
            planned.extend(sorted(hall_cues, key=lambda item: (item.window.start_ms, item.key.cue)))

        screening = Screening(screening_id, program, timelines, tuple(planned))
        save_frozen_screening(db, screening)
        return screening
