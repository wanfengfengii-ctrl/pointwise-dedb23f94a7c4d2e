from uuid import uuid4

from playback.cue_change import is_paused, note_first_start
from playback.local_store import FirstStart, find_first_start, insert_first_start
from playback.selection import can_start_cue, select_loaded_cue


class StartNotLoaded(ValueError):
    pass


class StartOutsideWindow(ValueError):
    pass


class StartPaused(ValueError):
    pass


def start_cue(db, hall, screening, cue, clock):
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous = find_first_start(db, hall, screening, cue)
        if previous is not None:
            return previous

        loaded = select_loaded_cue(db, hall, screening, cue)
        if loaded is None:
            raise StartNotLoaded('cue is not loaded in this hall')
        if is_paused(db, hall, screening, cue):
            raise StartPaused('the cue change for this cue has not reached a shared outcome yet')
        now_ms = clock.now_ms()
        if not can_start_cue(loaded, now_ms):
            raise StartOutsideWindow('the remaining hall window cannot accommodate the cue')

        first = FirstStart(screening, hall, cue, loaded.revision, loaded.audio.sample, now_ms, uuid4().hex)
        insert_first_start(db, first)
        note_first_start(db, screening, cue)
        return first
