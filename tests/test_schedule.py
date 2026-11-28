import json

from tests.support import FestivalCase, SAMPLES, script_data, slot


class ScheduleTests(FestivalCase):
    def test_freeze_two_timelines(self):
        self.register()
        frozen = self.freeze()
        self.assertEqual(frozen['halls'], {'A': 1000, 'B': 3000})
        expected = [
            {'hall': 'A', 'cue': 'arrival', 'revision': 'v1', 'start_ms': 1400, 'end_ms': 1700, 'duration_ms': 300},
            {'hall': 'B', 'cue': 'arrival', 'revision': 'v1', 'start_ms': 3400, 'end_ms': 3700, 'duration_ms': 300},
        ]
        self.assertEqual(frozen['cues'], expected)
        self.assertEqual(self.control('GET', '/screenings', query={'screening': 'S'}), frozen)
        for hall, begin, end in [('A', 1400, 1700), ('B', 3400, 3700)]:
            cue, = self.dispatch(hall)['envelope']['cues']
            self.assertEqual((cue['revision'], cue['start_ms'], cue['end_ms']), ('v1', begin, end))

    def test_slot_rejects_overrun(self):
        self.register(duration=301)
        self.freeze(status=422)
        self.control('GET', '/screenings', query={'screening': 'S'}, status=404)
        self.dispatch('A', status=404)
        self.dispatch('B', status=404)

    def test_initialize_preserves_registered_script(self):
        self.assertEqual(self.festival.initialize(), 0)
        self.register(program='guest', sample='guest-intro')
        self.assertEqual(self.festival.initialize(), 0)
        self.assertEqual(self.festival.initialize(), 0)
        frozen = self.freeze('guest-show', program='guest')
        self.assertEqual(frozen['program'], 'guest')
        self.assertEqual(self.dispatch('B', 'guest-show')['envelope']['cues'][0]['sample'], 'guest-intro')
        self.assertEqual(self.query_db('control', 'SELECT COUNT(*) FROM script_revisions'), [(3,)])

    def test_script_identity(self):
        original = self.register()
        self.assertEqual(self.register(), original)
        self.control('POST', '/scripts', script_data(sample='other-sample'), status=409)
        self.control('POST', '/scripts', script_data(duration=299), status=409)
        frozen = self.freeze()
        self.register(revision='v2', sample='ferry-at-pier')
        self.assertEqual(self.control('GET', '/screenings', query={'screening': 'S'}), frozen)
        self.freeze(status=409)
        loaded, = self.dispatch()['envelope']['cues']
        self.assertEqual((loaded['revision'], loaded['sample'], loaded['duration_ms']), ('v1', 'ferry-arriving', 300))

    def test_invalid_duration(self):
        incomplete = script_data()
        del incomplete['duration_ms']
        for body in [incomplete, *(script_data(duration=value) for value in (0, -1, 300.0, True, False, None))]:
            with self.subTest(body=body):
                self.control('POST', '/scripts', body, status=400)
        self.assertEqual(self.query_db('control', 'SELECT COUNT(*) FROM script_revisions'), [(0,)])

    def test_unknown_script(self):
        self.register(program='other')
        self.register(revision='v2')
        self.freeze(status=404)
        for hall in ('A', 'B'):
            self.dispatch(hall, status=404)
            self.assertEqual(self.wire.count('request', hall, 'POST', '/load'), 0)

    def test_adjacent_and_overlap(self):
        self.register()
        self.register(cue='exit', duration=180, sample='exit-door')
        show = self.freeze(slots=[slot('exit', start=700, end=900), slot()])
        self.assertEqual([(item['hall'], item['cue'], item['start_ms']) for item in show['cues']], [
            ('A', 'arrival', 1400), ('A', 'exit', 1700), ('B', 'arrival', 3400), ('B', 'exit', 3700),
        ])
        self.freeze('overlap', slots=[slot('exit', start=699, end=900), slot()], status=422)
        self.dispatch('A', 'overlap', status=404)

    def test_atomic_reject(self):
        self.register()
        self.register(cue='exit', duration=301, sample='exit-door')
        self.freeze(slots=[slot(), slot('exit', start=700, end=1000)], status=422)
        self.assertEqual(self.query_db('control', 'SELECT COUNT(*) FROM screenings'), [(0,)])
        self.assertEqual(self.query_db('control', 'SELECT COUNT(*) FROM planned_cues'), [(0,)])
        for hall in ('A', 'B'):
            self.dispatch(hall, status=404)
            self.assertEqual(self.wire.count('request', hall, 'POST', '/load'), 0)

    def test_sample_key_collision(self):
        catalogue = json.loads(SAMPLES.read_text(encoding='utf-8'))['revisions']
        owned = script_data(revision='preview', duration=280, sample='editor-owned-preview')
        self.assertEqual(self.control('POST', '/scripts', owned), owned)
        for _ in range(2):
            self.assertEqual(self.festival.initialize(), 0)
        stored = self.query_db('control', '''
            SELECT cue, revision, sample, duration_ms FROM script_revisions ORDER BY cue, revision
        ''')
        self.assertEqual(stored, [
            ('arrival', 'preview', 'editor-owned-preview', 280),
            ('exit', 'v1', catalogue[1]['sample'], catalogue[1]['duration_ms']),
        ])
        self.freeze(slots=[slot(revision='preview')])
        self.assertEqual(self.dispatch()['envelope']['cues'][0]['sample'], 'editor-owned-preview')
