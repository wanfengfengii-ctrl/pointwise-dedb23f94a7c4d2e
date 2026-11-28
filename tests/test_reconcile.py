from copy import deepcopy

from tests.support import FestivalCase


class ReconcileTests(FestivalCase):
    def test_one_hall_receipt_is_partial(self):
        self.provision()
        first = self.start()
        self.assertEqual(self.archive(first), first['receipt'])
        a, b = self.report()['rows']
        self.assertEqual((a['hall'], a['state'], a['planned_revision'], a['actual_revision']), ('A', 'confirmed', 'v1', 'v1'))
        self.assertEqual(a['evidence'], first['receipt'])
        self.assertEqual((b['hall'], b['state'], b['planned_revision'], b['actual_revision']), ('B', 'pending', 'v1', None))
        self.assertIsNone(b['evidence'])

    def test_late_receipt_closes_second_hall(self):
        self.provision()
        first_a = self.start()
        first_b = self.start('B')
        self.archive(first_a)
        self.assertEqual(self.report()['rows'][1]['state'], 'pending')
        saved = self.archive(first_b)
        self.assertEqual(self.archive(first_b), saved)
        self.assertEqual(self.query_db('control', '''
            SELECT receipt_id FROM first_evidence WHERE screening = ? AND hall = ?
        ''', ('S', 'B')), [(first_b['receipt']['receipt_id'],)])
        self.festival.restart('control')
        rows = self.report()['rows']
        self.assertEqual([row['state'] for row in rows], ['confirmed', 'confirmed'])
        self.assertEqual([row['evidence'] for row in rows], [first_a['receipt'], first_b['receipt']])

    def test_binding_conflict(self):
        self.provision()
        first = self.start('B')
        unchanged = self.report()
        forged_revision = deepcopy(first)
        forged_revision['revision'] = 'v2'
        forged_revision['receipt']['revision'] = 'v2'
        for body in [{**first, 'hall': 'A'}, {**first, 'revision': 'v2'}, forged_revision]:
            with self.subTest(body=body):
                self.archive(body, status=409)
                self.assertEqual(self.report(), unchanged)
        self.assertEqual(self.archive(first), first['receipt'])
        self.assertEqual([row['state'] for row in self.report()['rows']], ['pending', 'confirmed'])

    def test_unknown_screening(self):
        self.report('absent', status=404)

    def test_conflicting_replay(self):
        self.provision(duration=250)
        first_a = self.start()
        first_b = self.start('B')
        self.assertEqual(self.archive(first_a), first_a['receipt'])
        original = self.report()
        moved = deepcopy(first_a)
        moved['started_ms'] = 1401
        moved['receipt']['started_ms'] = 1401
        self.archive(moved, status=409)

        reused = deepcopy(first_b)
        reused['receipt']['receipt_id'] = first_a['receipt']['receipt_id']
        self.archive(reused, status=409)
        self.assertEqual(self.report(), original)
        self.assertEqual(self.archive(first_a), first_a['receipt'])
        self.assertEqual(self.archive(first_b), first_b['receipt'])
        self.assertEqual([row['state'] for row in self.report()['rows']], ['confirmed', 'confirmed'])
