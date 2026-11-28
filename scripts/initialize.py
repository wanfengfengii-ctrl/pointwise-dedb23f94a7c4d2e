from scripts.catalog import insert_revision_if_missing
from scripts.revisions import InvalidScript, parse_revision


def initialize_sample_revisions(db, sample_data):
    if not isinstance(sample_data, dict) or not isinstance(sample_data.get('revisions'), list):
        raise InvalidScript('sample data must contain a revisions array')
    revisions = [parse_revision(data) for data in sample_data['revisions']]
    if len({revision.key for revision in revisions}) != len(revisions):
        raise InvalidScript('sample data contains a duplicate revision key')

    with db:
        db.execute('BEGIN IMMEDIATE')
        for revision in revisions:
            insert_revision_if_missing(db, revision)
