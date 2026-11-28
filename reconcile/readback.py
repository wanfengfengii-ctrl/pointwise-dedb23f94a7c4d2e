from reconcile.coverage import build_coverage
from reconcile.history import list_evidence
from schedule.screenings import find_screening


class UnknownScreening(ValueError):
    pass


def read_screening_report(db, screening_id):
    screening = find_screening(db, screening_id)
    if screening is None:
        raise UnknownScreening('unknown screening')
    coverage = build_coverage(screening, list_evidence(db, screening_id))
    return {
        'screening': screening.screening,
        'program': screening.program,
        'rows': [item.as_dict() for item in coverage],
    }
