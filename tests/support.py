import json
import sqlite3
import unittest
from collections import defaultdict, deque
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import urlencode, urlsplit

from dispatch.control_http import main as control_main
from dispatch.control_http import make_control_handler
from playback.hall_http import make_hall_handler


SAMPLES = Path(__file__).resolve().parents[1] / 'examples' / 'festival.json'


class ManualClock:
    def __init__(self, initial):
        self._now = initial
        self._lock = Lock()

    def set(self, value):
        with self._lock:
            self._now = value

    def now_ms(self):
        with self._lock:
            return self._now


class RequestGate:
    def __init__(self):
        self.entered = Event()
        self.release = Event()

    def hold(self, request):
        self.entered.set()
        if not self.release.wait(5):
            raise RuntimeError('test did not release the held HTTP request')


class Wire:
    def __init__(self):
        self._actions = defaultdict(deque)
        self._log = defaultdict(list)
        self._lock = Lock()

    def _queue(self, key, action):
        with self._lock:
            self._actions[key].append(action)

    def drop_reply(self, service, method, path):
        self.replace_reply(service, method, path, lambda response: None)

    def replace_reply(self, service, method, path, transform):
        self._queue(('response', service, method, path), transform)

    def hold_request(self, service, method, path):
        gate = RequestGate()
        self._queue(('request', service, method, path), gate.hold)
        return gate

    def last(self, phase, service, method, path):
        with self._lock:
            return deepcopy(self._log[phase, service, method, path][-1])

    def count(self, phase, service, method, path):
        with self._lock:
            return len(self._log[phase, service, method, path])

    def _record(self, key, value):
        with self._lock:
            self._log[key].append(deepcopy(value))
            pending = self._actions[key]
            return pending.popleft() if pending else None

    def instrument(self, service, handler):
        wire = self

        class InstrumentedHandler(handler):
            def route(self, method, path, query, data):
                action = wire._record(('request', service, method, path), data)
                if action is not None:
                    action(data)
                return super().route(method, path, query, data)

            def respond(self, status, data):
                path = urlsplit(self.path).path
                action = wire._record(('response', service, self.command, path), (status, data))
                if action is not None:
                    replacement = action(deepcopy((status, data)))
                    if replacement is None:
                        self.close_connection = True
                        return
                    status, data = replacement
                super().respond(status, data)

        return InstrumentedHandler


class LiveServer:
    def __init__(self, handler):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('HTTP listener did not stop')


class Festival:
    def __init__(self, directory):
        self.databases = {name: Path(directory) / f'{name}.sqlite3' for name in ('control', 'A', 'B')}
        self.wire = Wire()
        self.clocks = {'A': ManualClock(1400), 'B': ManualClock(3400)}
        self.servers = {}
        self.hall_urls = {}

    def start(self, service):
        database = self.databases[service]
        if service == 'control':
            handler = make_control_handler(database, self.hall_urls, timeout=8)
        else:
            handler = make_hall_handler(database, service, self.clocks[service])
        server = LiveServer(self.wire.instrument(service, handler))
        self.servers[service] = server
        if service != 'control':
            self.hall_urls[service] = f'http://127.0.0.1:{server.port}'

    def stop(self, service):
        server = self.servers.pop(service, None)
        if server is not None:
            server.close()

    def restart(self, service):
        self.stop(service)
        self.start(service)

    def close(self):
        for service in tuple(self.servers):
            self.stop(service)

    def initialize(self):
        return control_main(['init', '--db', str(self.databases['control']), '--samples', str(SAMPLES)])

    def call(self, service, method, path, data=None, *, query=None):
        server = self.servers[service]
        target = path if query is None else f'{path}?{urlencode(query)}'
        with closing(HTTPConnection('127.0.0.1', server.port, timeout=10)) as connection:
            if data is None:
                connection.request(method, target)
            else:
                connection.request(method, target, json.dumps(data).encode('utf-8'),
                                   {'Content-Type': 'application/json'})
            with connection.getresponse() as response:
                return response.status, json.load(response)


def script_data(program='harbor', cue='arrival', revision='v1', duration=300, sample='ferry-arriving'):
    return {'program': program, 'cue': cue, 'revision': revision, 'sample': sample, 'duration_ms': duration}


def slot(cue='arrival', revision='v1', start=400, end=700):
    return {'cue': cue, 'revision': revision, 'start_ms': start, 'end_ms': end}


def screening_data(screening='S', program='harbor', slots=None):
    return {
        'screening': screening,
        'program': program,
        'halls': {'A': 1000, 'B': 3000},
        'slots': [slot()] if slots is None else slots,
    }


class FestivalCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.festival = Festival(directory)
        self.addCleanup(self.festival.close)
        for service in ('A', 'B', 'control'):
            self.festival.start(service)
        self.wire = self.festival.wire

    def expect(self, service, method, path, data=None, *, status=200, query=None):
        actual_status, response = self.festival.call(service, method, path, data, query=query)
        self.assertEqual(actual_status, status, response)
        return response

    def control(self, method, path, data=None, *, status=200, query=None):
        return self.expect('control', method, path, data, status=status, query=query)

    def register(self, **kwargs):
        return self.control('POST', '/scripts', script_data(**kwargs))

    def freeze(self, screening='S', *, program='harbor', slots=None, status=200):
        return self.control('POST', '/screenings', screening_data(screening, program, slots), status=status)

    def dispatch(self, hall='A', screening='S', *, status=200):
        return self.control('POST', '/dispatch', {'screening': screening, 'hall': hall}, status=status)

    def delivery(self, hall='A', screening='S', *, status=200):
        return self.control('GET', '/dispatch', status=status, query={'screening': screening, 'hall': hall})

    def start(self, hall='A', screening='S', cue='arrival', *, status=200):
        return self.expect(hall, 'POST', '/start', {'screening': screening, 'cue': cue}, status=status)

    def first(self, hall='A', screening='S', cue='arrival', *, status=200):
        return self.expect(hall, 'GET', '/start', status=status, query={'screening': screening, 'cue': cue})

    def report(self, screening='S', *, status=200):
        return self.control('GET', '/reports', status=status, query={'screening': screening})

    def archive(self, first, *, status=200):
        return self.control('POST', '/receipts', first, status=status)

    def provision(self, halls=('A', 'B'), *, duration=300):
        self.register(duration=duration)
        self.freeze()
        return {hall: self.dispatch(hall) for hall in halls}

    def query_db(self, service, sql, parameters=()):
        with closing(sqlite3.connect(self.festival.databases[service])) as db:
            return db.execute(sql, parameters).fetchall()
