import json
from http.client import RemoteDisconnected

from tests.support import FestivalCase, SAMPLES


class WorkflowTests(FestivalCase):
    def test_full_day(self):
        day = json.loads(SAMPLES.read_text(encoding='utf-8'))['day']
        request = day['screening']
        screening = request['screening']
        self.assertEqual(self.festival.initialize(), 0)
        registered = self.control('POST', '/scripts', day['script'])
        self.assertEqual(registered, day['script'])
        frozen = self.control('POST', '/screenings', request)
        expected_windows = {'A': [1400, 1700], 'B': [3400, 3700]}
        actual_windows = {cue['hall']: [cue['start_ms'], cue['end_ms']] for cue in frozen['cues']}
        self.assertEqual(actual_windows, expected_windows)
        self.assertEqual([cue['revision'] for cue in frozen['cues']], ['v1', 'v1'])

        deliveries = {}
        for hall in ('A', 'B'):
            record = self.dispatch(hall, screening)
            deliveries[hall] = record
            envelope = record['envelope']
            cue, = envelope['cues']
            self.assertEqual((record['state'], envelope['hall'], envelope['screening']), ('confirmed', hall, screening))
            self.assertEqual([cue['start_ms'], cue['end_ms']], actual_windows[hall])
            self.assertEqual((cue['cue'], cue['revision'], cue['sample'], cue['duration_ms']),
                             ('arrival', 'v1', 'ferry-arriving', 300))
            self.assertEqual(record['receipt']['delivery_id'], envelope['delivery_id'])
            self.assertEqual(self.expect(hall, 'GET', '/load', query={'screening': screening}), {
                'envelope': envelope, 'receipt': record['receipt'],
            })
        self.assertNotEqual(deliveries['A']['envelope']['delivery_id'], deliveries['B']['envelope']['delivery_id'])

        self.festival.stop('control')
        self.wire.drop_reply('A', 'POST', '/start')
        with self.assertRaises(RemoteDisconnected):
            self.start('A', screening)
        first_a_status, first_a = self.wire.last('response', 'A', 'POST', '/start')
        self.assertEqual(first_a_status, 200)
        first_b = self.start('B', screening)
        self.festival.start('control')
        unreported = self.report(screening)['rows']
        self.assertEqual([row['state'] for row in unreported], ['pending', 'pending'])
        self.assertEqual(self.dispatch('A', screening), deliveries['A'])

        self.festival.restart('A')
        self.festival.clocks['A'].set(1700)
        self.assertEqual(self.start('A', screening), first_a)
        self.assertEqual(self.first('B', screening), first_b)
        firsts = {'A': first_a, 'B': first_b}
        starts = {hall: [first['revision'], first['sample'], first['started_ms']] for hall, first in firsts.items()}
        expected_starts = {'A': ['v1', 'ferry-arriving', 1400], 'B': ['v1', 'ferry-arriving', 3400]}
        self.assertEqual(starts, expected_starts)
        for hall, first in firsts.items():
            receipt = first['receipt']
            self.assertTrue(receipt['receipt_id'])
            self.assertEqual((receipt['screening'], receipt['hall'], receipt['cue'], receipt['revision'], receipt['started_ms']),
                             (screening, hall, 'arrival', 'v1', expected_starts[hall][2]))
        self.assertNotEqual(first_a['receipt']['receipt_id'], first_b['receipt']['receipt_id'])

        self.assertEqual(self.archive(first_a), first_a['receipt'])
        partial = self.report(screening)['rows']
        self.assertEqual([row['state'] for row in partial], ['confirmed', 'pending'])
        self.assertEqual([row['evidence'] for row in partial], [first_a['receipt'], None])
        self.assertEqual(self.archive(first_b), first_b['receipt'])
        self.assertEqual(self.archive(first_b), first_b['receipt'])
        self.festival.restart('control')
        complete = self.report(screening)['rows']
        self.assertEqual([row['hall'] for row in complete], ['A', 'B'])
        self.assertEqual([row['state'] for row in complete], ['confirmed', 'confirmed'])
        self.assertEqual([row['actual_revision'] for row in complete], ['v1', 'v1'])
        self.assertEqual([row['evidence'] for row in complete], [first_a['receipt'], first_b['receipt']])
        self.assertEqual(self.query_db('control', 'SELECT hall, COUNT(*) FROM first_evidence GROUP BY hall ORDER BY hall'),
                         [('A', 1), ('B', 1)])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'n8.full_day',
            'input': day,
            'expected': {'windows': expected_windows},
            'actual': {'windows': actual_windows},
            'downstream_expected': {
                'first_starts': expected_starts, 'before_reporting': ['pending', 'pending'],
                'partial': ['confirmed', 'pending'], 'complete': ['confirmed', 'confirmed'],
            },
            'downstream_actual': {
                'first_starts': starts, 'before_reporting': [row['state'] for row in unreported],
                'partial': [row['state'] for row in partial], 'complete': [row['state'] for row in complete],
                'receipts': [row['evidence'] for row in complete],
            },
            'code_paths': [
                'scripts/initialize.py', 'schedule/timeline.py', 'schedule/freeze.py', 'dispatch/prepare.py',
                'dispatch/delivery.py', 'playback/intake.py', 'playback/start.py', 'reconcile/receipt_intake.py',
                'reconcile/readback.py',
            ],
            'oracle': '手算 1000 和 3000 各加 400 与 700，两厅在各自左端开播。按实际报送厅推导待确认和确认顺序，核对持久首执与 HTTP 原回执相同。',
        }, ensure_ascii=False, sort_keys=True), flush=True)
