from playback.local_store import find_loaded_cue


def select_loaded_cue(db, hall, screening, cue):
    return find_loaded_cue(db, hall, screening, cue)


def can_start_cue(cue, now_ms):
    window = cue.window
    return (
        window.start_ms <= now_ms < window.end_ms
        and now_ms + cue.audio.duration_ms <= window.end_ms
    )
