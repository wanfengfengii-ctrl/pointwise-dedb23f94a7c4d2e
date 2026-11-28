from concurrent.futures import ThreadPoolExecutor
from http.client import RemoteDisconnected

from tests.support import FestivalCase


class PlaybackTests(FestivalCase):
    def test_offline_start_and_restart(self):
        envelopes = self.provision()
        self.festival.stop('control')
        first = self.start()
        sent, = envelopes['A']['envelope']['cues']
        self.assertEqual((first['revision'], first['sample']), (sent['revision'], sent['sample']))
        self.assertEqual(first['started_ms'], 1400)
        self.assertEqual(first['receipt']['hall'], 'A')
        self.festival.restart('A')
        self.assertEqual(self.start(), first)
        self.assertEqual(self.first(), first)
        self.assertEqual(self.start('B')['started_ms'], 3400)

    def test_window_right_end_rejects_start(self):
        self.provision(('A',))
        self.festival.clocks['A'].set(1700)
        self.start(status=422)
        self.first(status=404)
        self.assertEqual(self.query_db('A', 'SELECT COUNT(*) FROM first_starts'), [(0,)])

    def test_retry_after_window(self):
        self.provision(('A',))
        self.wire.drop_reply('A', 'POST', '/start')
        with self.assertRaises(RemoteDisconnected):
            self.start()
        status, committed = self.wire.last('response', 'A', 'POST', '/start')
        self.assertEqual(status, 200)
        self.assertEqual((committed['revision'], committed['started_ms']), ('v1', 1400))
        self.assertTrue(committed['receipt']['receipt_id'])
        self.festival.restart('A')
        self.festival.clocks['A'].set(1700)
        self.assertEqual(self.start(), committed)
        self.assertEqual(self.first(), committed)
        self.assertEqual(self.query_db('A', 'SELECT COUNT(*) FROM first_starts'), [(1,)])

    def test_concurrent_start(self):
        self.provision(('A',))
        gates = [self.wire.hold_request('A', 'POST', '/start') for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as executor:
            requests = [executor.submit(self.start) for _ in gates]
            try:
                for gate in gates:
                    self.assertTrue(gate.entered.wait(4))
            finally:
                for gate in gates:
                    gate.release.set()
            first, repeated = [request.result(timeout=10) for request in requests]
        self.assertEqual(first, repeated)
        self.assertEqual(first['started_ms'], 1400)
        self.assertEqual(self.query_db('A', 'SELECT receipt_id FROM first_starts'), [(first['receipt']['receipt_id'],)])

    def test_before_window(self):
        self.provision(('A',))
        self.festival.clocks['A'].set(1399)
        self.start(status=422)
        self.first(status=404)
        self.assertEqual(self.query_db('A', 'SELECT COUNT(*) FROM first_starts'), [(0,)])
        self.festival.clocks['A'].set(1400)
        self.assertEqual(self.start()['started_ms'], 1400)

    def test_remaining_time(self):
        self.register(duration=250)
        for screening in ('fits', 'overruns'):
            self.freeze(screening)
            self.dispatch('A', screening)
        self.festival.clocks['A'].set(1450)
        self.assertEqual(self.start(screening='fits')['started_ms'], 1450)
        self.festival.clocks['A'].set(1451)
        self.start(screening='overruns', status=422)
        self.first(screening='overruns', status=404)
        self.assertEqual(self.query_db('A', 'SELECT screening, started_ms FROM first_starts'), [('fits', 1450)])
