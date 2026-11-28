import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from scripts.revisions import read_identifier


class HTTPProblem(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def query_fields(query, *fields):
    values = []
    for field in fields:
        supplied = query.get(field, [])
        if len(supplied) != 1:
            raise ValueError(f'exactly one {field} parameter is required')
        values.append(read_identifier(supplied[0], field))
    return tuple(values)


class JSONHandler(BaseHTTPRequestHandler):
    error_status = {}

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def _handle(self):
        try:
            target = urlsplit(self.path)
            query = parse_qs(target.query, keep_blank_values=True)
            data = self._read_body() if self.command == 'POST' else None
            status, result = self.route(self.command, target.path, query, data)
        except HTTPProblem as error:
            status, result = error.status, {'error': str(error)}
        except ValueError as error:
            status = self.error_status.get(type(error), 400)
            result = {'error': str(error)}
        self.respond(status, result)

    def _read_body(self):
        length = int(self.headers.get('Content-Length', '0'))
        if length <= 0:
            raise ValueError('a JSON object body is required')
        payload = self.rfile.read(length)
        if len(payload) != length:
            raise ValueError('incomplete request body')
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError('a JSON object body is required')
        return data

    def respond(self, status, data):
        payload = json.dumps(data, ensure_ascii=True).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, format, *args):
        return


def serve_loopback(port, handler):
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
