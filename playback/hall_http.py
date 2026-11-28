import argparse
import sqlite3
from contextlib import closing

from dispatch.envelopes import decode_envelope, encode_envelope, encode_load_receipt
from dispatch.http_json import HTTPProblem, JSONHandler, query_fields, serve_loopback
from playback.clock import make_hall_clock
from playback.cue_change import ChangeNotFound, create_change_schema, finalize_cut, prepare_cut
from playback.intake import LoadConflict, load_delivery
from playback.local_store import (
    create_hall_schema, find_first_start, find_screening_load, open_hall_db, resolve_hall_anchor,
)
from playback.start import StartNotLoaded, StartOutsideWindow, StartPaused, start_cue
from schedule.timeline import HALLS
from scripts.revisions import read_fields


def make_hall_handler(database, hall, clock=None, *, anchor_ms=None, anchor_monotonic_ns=None):
    if hall not in HALLS:
        raise ValueError('unknown hall')
    with closing(open_hall_db(database)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            create_hall_schema(db)
            create_change_schema(db)
        anchor = resolve_hall_anchor(db, hall, anchor_ms, anchor_monotonic_ns)
    if clock is None:
        clock = make_hall_clock(*anchor)

    class HallHandler(JSONHandler):
        error_status = {
            LoadConflict: 409,
            StartNotLoaded: 404,
            StartOutsideWindow: 422,
            ChangeNotFound: 404,
        }

        def route(self, method, path, query, data):
            endpoint = method, path
            with closing(open_hall_db(database)) as db:
                if endpoint == ('POST', '/load'):
                    # Reject an explicitly misaddressed envelope before interpreting its cues.
                    target, = read_fields(data, 'hall')
                    if target != hall:
                        raise LoadConflict('delivery is addressed to another hall')
                    receipt = load_delivery(db, hall, decode_envelope(data))
                    return 200, encode_load_receipt(receipt)
                if endpoint == ('GET', '/load'):
                    screening, = query_fields(query, 'screening')
                    loaded = find_screening_load(db, hall, screening)
                    if loaded is None:
                        raise HTTPProblem(404, 'no delivery is loaded for this screening')
                    envelope, receipt = loaded
                    return 200, {'envelope': encode_envelope(envelope), 'receipt': encode_load_receipt(receipt)}
                if endpoint == ('POST', '/start'):
                    screening, cue = read_fields(data, 'screening', 'cue')
                    try:
                        return 200, start_cue(db, hall, screening, cue, clock).as_dict()
                    except StartPaused:
                        return 202, {'state': 'pending'}
                if endpoint == ('GET', '/start'):
                    screening, cue = query_fields(query, 'screening', 'cue')
                    first = find_first_start(db, hall, screening, cue)
                    if first is None:
                        raise HTTPProblem(404, 'no first start for this cue')
                    return 200, first.as_dict()
                if endpoint == ('POST', '/cue-change/prepare'):
                    screening, cue, request_id = read_fields(data, 'screening', 'cue', 'request_id')
                    return 200, prepare_cut(db, hall, screening, cue, request_id)
                if endpoint == ('POST', '/cue-change/finalize'):
                    screening, cue, request_id, state = read_fields(
                        data, 'screening', 'cue', 'request_id', 'state')
                    revision, sample = read_fields(data, 'revision', 'sample')
                    from scripts.segments import read_milliseconds
                    duration_ms = read_milliseconds(data.get('duration_ms'), 'duration_ms', minimum=1)
                    outcome = finalize_cut(db, hall, screening, cue, request_id, state,
                                           revision, sample, duration_ms)
                    return 200, outcome
                raise HTTPProblem(404, 'unknown hall interface')

    return HallHandler


def run_hall(database, hall, port, *, anchor_ms=None, anchor_monotonic_ns=None):
    handler = make_hall_handler(
        database, hall, anchor_ms=anchor_ms, anchor_monotonic_ns=anchor_monotonic_ns,
    )
    serve_loopback(port, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description='单厅口述提示播放代理')
    parser.add_argument('--db', required=True)
    parser.add_argument('--hall', required=True, choices=HALLS)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--anchor-ms', type=int)
    parser.add_argument('--anchor-monotonic-ns', type=int)
    args = parser.parse_args(argv)
    if args.anchor_monotonic_ns is not None and args.anchor_ms is None:
        parser.error('--anchor-monotonic-ns requires --anchor-ms')
    try:
        run_hall(args.db, args.hall, args.port,
                 anchor_ms=args.anchor_ms, anchor_monotonic_ns=args.anchor_monotonic_ns)
    except (OSError, OverflowError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f'{error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
