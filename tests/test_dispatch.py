from copy import deepcopy

from tests.support import FestivalCase


class DispatchTests(FestivalCase):
    def _lost_load(self):
        self.register()
        self.freeze()
        self.wire.drop_reply('A', 'POST', '/load')
        pending = self.dispatch(status=202)
        self.assertEqual(pending['state'], 'pending')
        self.assertIsNone(pending['receipt'])
        outbound = self.wire.last('request', 'A', 'POST', '/load')
        accepted_status, accepted = self.wire.last('response', 'A', 'POST', '/load')
        self.assertEqual(accepted_status, 200)
        self.assertEqual(outbound, pending['envelope'])
        self.assertEqual(accepted['delivery_id'], outbound['delivery_id'])
        return pending, accepted

    def _assert_isolated_retry(self, pending, accepted):
        confirmed = self.dispatch()
        self.assertEqual(confirmed['state'], 'confirmed')
        self.assertEqual(confirmed['envelope'], pending['envelope'])
        self.assertEqual(confirmed['receipt'], accepted)
        self.assertEqual(self.wire.count('request', 'A', 'POST', '/load'), 2)
        self.assertEqual(self.wire.last('request', 'A', 'POST', '/load'), pending['envelope'])
        self.assertEqual(self.delivery(), confirmed)
        self.assertEqual(self.dispatch(), confirmed)
        self.assertEqual(self.wire.count('request', 'A', 'POST', '/load'), 2)
        self.delivery('B', status=404)
        self.expect('B', 'GET', '/load', query={'screening': 'S'}, status=404)
        self.assertEqual(self.wire.count('request', 'B', 'POST', '/load'), 0)

    def test_dispatch_retries_same_delivery(self):
        self._assert_isolated_retry(*self._lost_load())

    def test_retry_after_restart(self):
        pending, accepted = self._lost_load()
        self.festival.restart('A')
        self.festival.restart('control')
        self.assertEqual(self.delivery(), pending)
        self.assertEqual(self.expect('A', 'GET', '/load', query={'screening': 'S'}), {
            'envelope': pending['envelope'], 'receipt': accepted,
        })
        self._assert_isolated_retry(pending, accepted)

    def test_receipt_binding(self):
        self.register()
        self.freeze()
        bad_bindings = {'hall': 'B', 'screening': 'different-screening', 'delivery_id': 'different-delivery'}
        envelope = None
        for field, value in bad_bindings.items():
            with self.subTest(field=field):
                def change_binding(response):
                    status, data = response
                    return status, {**data, field: value}

                self.wire.replace_reply('A', 'POST', '/load', change_binding)
                pending = self.dispatch(status=202)
                if envelope is None:
                    envelope = pending['envelope']
                self.assertEqual(pending, {'state': 'pending', 'envelope': envelope, 'receipt': None})
                self.assertEqual(self.delivery(), pending)
        _, real_receipt = self.wire.last('response', 'A', 'POST', '/load')
        self.assertEqual(self.dispatch(), {'state': 'confirmed', 'envelope': envelope, 'receipt': real_receipt})
        self.delivery('B', status=404)

    def test_unknown_target(self):
        self.register()
        self.freeze()
        self.dispatch('A', 'absent', status=404)
        self.dispatch('C', status=404)
        self.assertEqual(self.query_db('control', 'SELECT COUNT(*) FROM deliveries'), [(0,)])
        for hall in ('A', 'B'):
            self.assertEqual(self.wire.count('request', hall, 'POST', '/load'), 0)

    def test_rejects_wrong_hall(self):
        self.register()
        self.freeze()
        gate = self.wire.hold_request('A', 'POST', '/load')
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=1) as executor:
            sending = executor.submit(self.dispatch)
            try:
                self.assertTrue(gate.entered.wait(4))
                envelope = self.wire.last('request', 'A', 'POST', '/load')
                self.expect('B', 'POST', '/load', envelope, status=409)
                self.festival.clocks['B'].set(1400)
                self.start('B', status=404)
                self.expect('B', 'GET', '/load', query={'screening': 'S'}, status=404)
            finally:
                gate.release.set()
            confirmed = sending.result(timeout=10)
        self.assertEqual(confirmed['envelope'], envelope)
        self.assertEqual(self.start()['revision'], 'v1')

    def test_changed_envelope(self):
        original = self.provision(('A',))['A']
        changed = deepcopy(original['envelope'])
        changed['cues'][0]['sample'] = 'different-sample'
        self.expect('A', 'POST', '/load', changed, status=409)
        self.assertEqual(self.expect('A', 'POST', '/load', original['envelope']), original['receipt'])
        self.assertEqual(self.start()['sample'], 'ferry-arriving')
        self.assertEqual(self.query_db('A', 'SELECT COUNT(*) FROM loaded_deliveries'), [(1,)])
