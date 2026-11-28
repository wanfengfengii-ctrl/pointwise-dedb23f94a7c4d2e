from concurrent.futures import ThreadPoolExecutor
from http.client import RemoteDisconnected

from tests.support import FestivalCase


def change_data(request_id='M1', screening='S', cue='arrival',
                expected='v1', new='preview'):
    return {
        'request_id': request_id, 'screening': screening, 'cue': cue,
        'expected_revision': expected, 'new_revision': new,
    }


class CueChangeTests(FestivalCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.festival.initialize(), 0)
        self.register()

    def change(self, request_id='M1', *, status=200, **kwargs):
        return self.control('POST', '/cue-changes',
                            change_data(request_id=request_id, **kwargs), status=status)

    def post_change(self, data, *, status):
        return self.control('POST', '/cue-changes', data, status=status)

    def read_change(self, request_id='M1'):
        return self.control('GET', '/cue-changes', query={'request_id': request_id})

    def test_both_halls_switch_together(self):
        original = self.provision()
        view = self.change()
        self.assertEqual(view['state'], 'applied')
        self.assertEqual(view['effective_revision'], 'preview')
        self.assertEqual([view[key] for key in (
            'request_id', 'screening', 'cue', 'expected_revision', 'new_revision')],
            ['M1', 'S', 'arrival', 'v1', 'preview'])

        self.festival.clocks['A'].set(1440)
        self.festival.clocks['B'].set(3440)
        first_a = self.start('A')
        first_b = self.start('B')
        self.assertEqual((first_a['revision'], first_a['sample'], first_a['started_ms']),
                         ('preview', 'arrival-rehearsal', 1440))
        self.assertEqual((first_b['revision'], first_b['started_ms']), ('preview', 3440))

        # The original pre-delivery and its receipt survive a re-dispatch.
        for hall in ('A', 'B'):
            retried = self.dispatch(hall)
            self.assertEqual(retried, original[hall])
            self.assertEqual(retried['envelope']['cues'][0]['revision'], 'v1')

        self.assertEqual(self.archive(first_a), first_a['receipt'])
        self.assertEqual(self.archive(first_b), first_b['receipt'])
        rows = self.report()['rows']
        self.assertEqual([(row['planned_revision'], row['actual_revision'], row['state']) for row in rows],
                         [('v1', 'preview', 'confirmed'), ('v1', 'preview', 'confirmed')])
        self.assertEqual([row['evidence'] for row in rows], [first_a['receipt'], first_b['receipt']])

        self.festival.restart('control')
        self.assertEqual(self.read_change(), view)
        self.assertEqual([row['actual_revision'] for row in self.report()['rows']], ['preview', 'preview'])

    def test_first_start_rejects_change(self):
        self.provision()
        self.festival.clocks['A'].set(1400)
        self.wire.drop_reply('A', 'POST', '/start')
        with self.assertRaises(RemoteDisconnected):
            self.start('A')
        first_a = self.wire.last('response', 'A', 'POST', '/start')[1]
        self.assertEqual(first_a['revision'], 'v1')

        view = self.change()
        self.assertEqual(view['state'], 'rejected')
        self.assertEqual(view['effective_revision'], 'v1')

        first_b = self.start('B')
        self.assertEqual(first_b['revision'], 'v1')
        self.assertEqual(self.first('A'), first_a)
        self.assertEqual(self.archive(first_a), first_a['receipt'])
        self.assertEqual(self.archive(first_b), first_b['receipt'])
        self.assertEqual([row['actual_revision'] for row in self.report()['rows']], ['v1', 'v1'])

    def test_unreachable_hall_leaves_change_pending_then_resumes(self):
        self.register(cue='exit', revision='v1', sample='exit-door', duration=180)
        self.freeze(slots=[
            {'cue': 'arrival', 'revision': 'v1', 'start_ms': 400, 'end_ms': 700},
            {'cue': 'exit', 'revision': 'v1', 'start_ms': 100, 'end_ms': 280},
        ])
        for hall in ('A', 'B'):
            self.dispatch(hall)

        # B pauses arrival but its acknowledgement never reaches the controller.
        self.wire.drop_reply('B', 'POST', '/cue-change/prepare')
        pending = self.change(status=202)
        self.assertEqual((pending['state'], pending['effective_revision']), ('pending', None))
        self.assertEqual(self.read_change(), pending)

        # A also holds the target cue, but B still plays the other cue in its window.
        self.assertEqual(self.start('A', status=202), {'state': 'pending'})
        self.festival.clocks['B'].set(3100)
        self.assertEqual(self.start('B', cue='exit')['revision'], 'v1')
        self.festival.clocks['B'].set(3400)
        self.assertEqual(self.start('B', status=202), {'state': 'pending'})
        self.first('B', status=404)

        # Same cue, another request identifier, and a rebound identifier are refused.
        self.post_change(change_data('M2'), status=409)
        self.post_change(change_data(new='other'), status=409)
        self.post_change(change_data(expected='preview'), status=409)

        # Rebuild the lost hall and resume the same request number.
        self.festival.restart('B')
        applied = self.change()
        self.assertEqual((applied['state'], applied['effective_revision']), ('applied', 'preview'))
        self.festival.clocks['A'].set(1440)
        first_a = self.start('A')
        first_b = self.start('B')
        self.assertEqual((first_a['revision'], first_a['started_ms']), ('preview', 1440))
        self.assertEqual((first_b['revision'], first_b['started_ms']), ('preview', 3400))

    def test_hall_misses_terminal_and_client_reply_is_lost(self):
        self.provision()
        gate = self.wire.hold_request('A', 'POST', '/cue-change/finalize')
        with ThreadPoolExecutor(max_workers=1) as executor:
            sending = executor.submit(self.change)
            try:
                self.assertTrue(gate.entered.wait(4))
                # B is down before its finalize, so it keeps the old revision paused.
                self.festival.stop('B')
            finally:
                gate.release.set()
            applied = sending.result(timeout=10)
        self.assertEqual((applied['state'], applied['effective_revision']), ('applied', 'preview'))

        first_a = self.start('A')
        self.assertEqual(first_a['revision'], 'preview')
        self.festival.restart('B')
        self.festival.clocks['B'].set(3400)
        self.assertEqual(self.start('B', status=202), {'state': 'pending'})

        # Drop the controller's terminal reply and retry by request number.
        self.wire.drop_reply('control', 'POST', '/cue-changes')
        with self.assertRaises(RemoteDisconnected):
            self.change()
        self.assertEqual(self.read_change(), applied)
        first_b = self.start('B')
        self.assertEqual((first_b['revision'], first_b['started_ms']), ('preview', 3400))

    def test_switch_keeps_effective_revision_against_stale_predelivery(self):
        original = self.provision()
        self.assertEqual(self.change()['state'], 'applied')
        # Re-posting the old pre-delivery must neither conflict nor revert the cut.
        self.assertEqual(self.expect('A', 'POST', '/load', original['A']['envelope']),
                         original['A']['receipt'])
        self.assertEqual(self.expect('B', 'POST', '/load', original['B']['envelope']),
                         original['B']['receipt'])
        self.festival.clocks['A'].set(1440)
        self.festival.clocks['B'].set(3440)
        self.assertEqual(self.start('A')['revision'], 'preview')
        self.assertEqual(self.start('B')['revision'], 'preview')

    def test_invalid_change_requests(self):
        self.register(revision='v2', sample='ferry-at-pier', duration=301)
        self.register(revision='missing')  # bound to the same cue for a 404 case below is not used
        self.freeze()
        for hall in ('A', 'B'):
            self.dispatch(hall)
        self.post_change({'request_id': 'M1', 'screening': 'S', 'cue': 'arrival',
                          'expected_revision': 'v1'}, status=400)
        self.post_change(change_data(new='v1'), status=400)
        self.post_change(change_data(expected='v3'), status=409)
        self.post_change(change_data(new='unknown'), status=404)
        self.post_change(change_data(new='v2'), status=422)
        self.post_change(change_data(screening='absent'), status=404)
        self.post_change(change_data(cue='absent'), status=404)
        self.control('GET', '/cue-changes', query={'request_id': 'M9'}, status=404)
        self.assertEqual(self.report()['rows'][0]['state'], 'pending')

    def test_switch_survives_hall_restart_and_original_load_replays(self):
        original = self.provision()
        self.assertEqual(self.change()['state'], 'applied')
        self.festival.restart('A')
        self.festival.restart('B')
        # The pre-delivery itself is still readable exactly as sent, on both the
        # controller and the hall, and does not carry the switched revision.
        for hall in ('A', 'B'):
            self.assertEqual(self.expect(hall, 'GET', '/load', query={'screening': 'S'}), {
                'envelope': original[hall]['envelope'], 'receipt': original[hall]['receipt'],
            })
            self.assertEqual(self.delivery(hall), original[hall])
            self.assertEqual(self.expect(hall, 'POST', '/load', original[hall]['envelope']),
                             original[hall]['receipt'])
        self.festival.clocks['A'].set(1440)
        self.festival.clocks['B'].set(3440)
        self.assertEqual(self.start('A')['revision'], 'preview')
        self.assertEqual(self.start('B')['revision'], 'preview')

    def test_unloaded_screening_refuses_change(self):
        self.freeze()
        self.post_change(change_data(), status=409)

    def test_switched_duration_is_checked_against_remaining_window(self):
        self.provision()
        self.assertEqual(self.change()['state'], 'applied')
        self.festival.clocks['A'].set(1441)
        self.start('A', status=422)  # 1441 + 260 overruns 1700
        self.first('A', status=404)
        self.festival.clocks['A'].set(1440)
        self.assertEqual(self.start('A')['revision'], 'preview')

    def test_second_change_from_current_effective_revision(self):
        self.provision()
        self.register(revision='v2', sample='ferry-at-pier', duration=240)
        first = self.change('M1')
        self.assertEqual((first['state'], first['effective_revision']), ('applied', 'preview'))
        stale = self.change('M2', status=409, expected='v1', new='v2')
        second = self.change('M2', expected='preview', new='v2')
        self.assertEqual((second['state'], second['effective_revision']), ('applied', 'v2'))
        self.festival.clocks['A'].set(1440)
        started = self.start('A')
        self.assertEqual((started['revision'], started['sample']), ('v2', 'ferry-at-pier'))
        # The older terminal still reads back unchanged even after M2.
        self.assertEqual(self.read_change('M1'), first)
        # Re-posting the older terminal must not roll the halls back to preview.
        self.assertEqual(self.change('M1'), first)
        self.festival.clocks['B'].set(3440)
        self.assertEqual(self.start('B')['revision'], 'v2')
        self.assertEqual(self.archive(started), started['receipt'])
        row = self.report()['rows'][0]
        self.assertEqual((row['planned_revision'], row['actual_revision'], row['state']),
                         ('v1', 'v2', 'confirmed'))
