from scripts.catalog import find_revision, insert_revision_if_missing
from scripts.revisions import InvalidScript as InvalidScript
from scripts.revisions import parse_revision


class RevisionConflict(ValueError):
    pass


def register_script(db, data):
    proposed = parse_revision(data)
    with db:
        db.execute('BEGIN IMMEDIATE')
        saved = find_revision(db, proposed.key)
        if saved is not None:
            if saved != proposed:
                raise RevisionConflict('the revision key is already bound to different content')
            return saved
        insert_revision_if_missing(db, proposed)
        return proposed
