from dataclasses import dataclass

from reconcile.history import FirstEvidence
from schedule.screenings import PlannedCue


@dataclass(frozen=True)
class CueCoverage:
    plan: PlannedCue
    evidence: FirstEvidence | None

    def as_dict(self):
        result = self.plan.as_dict()
        result['planned_revision'] = result.pop('revision')
        result['state'] = 'pending'
        result['actual_revision'] = None
        result['evidence'] = None
        if self.evidence is not None:
            result['state'] = 'confirmed'
            result['actual_revision'] = self.evidence.revision
            result['evidence'] = self.evidence.as_dict()
        return result


def build_coverage(screening, evidence):
    by_cue = {(item.screening, item.hall, item.cue): item for item in evidence}
    ordered = sorted(screening.cues, key=lambda item: (item.hall, item.window.start_ms, item.key.cue))
    return tuple(
        CueCoverage(plan, by_cue.get((screening.screening, plan.hall, plan.key.cue)))
        for plan in ordered
    )
