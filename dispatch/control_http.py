import argparse
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from dispatch.control_store import initialize_control_schema, open_control_db
from dispatch.cues import (
    ChangeBindingConflict, ChangeBusy, ChangeParameterConflict, DeliveryNotLoaded,
    NewRevisionTooLong, StaleChangeRevision, UnknownChangeRequest, UnknownChangeTarget,
    read_change, submit_change,
)
from dispatch.delivery import dispatch_to_hall
from dispatch.http_json import HTTPProblem, JSONHandler, query_fields, serve_loopback
from dispatch.prepare import MissingDeliveryScript, UnknownDeliveryTarget
from dispatch.receipts import find_delivery
from reconcile.readback import UnknownScreening, read_screening_report
from reconcile.receipt_intake import EvidenceConflict, submit_receipt
from schedule.freeze import ScreeningAlreadyFrozen, UnknownScript, freeze_screening
from schedule.screenings import find_screening
from schedule.timeline import HALLS
from schedule.windows import InvalidWindow
from scripts.initialize import initialize_sample_revisions
from scripts.register import InvalidScript, RevisionConflict, register_script
from scripts.revisions import read_fields


def make_control_handler(database, hall_urls, *, timeout=3):
    if set(hall_urls) != set(HALLS):
        raise ValueError('both hall addresses are required')
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('timeout must be positive and finite')
    initialize_control_schema(database)

    class ControlHandler(JSONHandler):
        error_status = {
            InvalidScript: 400,
            RevisionConflict: 409,
            InvalidWindow: 422,
            UnknownScript: 404,
            ScreeningAlreadyFrozen: 409,
            MissingDeliveryScript: 404,
            UnknownDeliveryTarget: 404,
            EvidenceConflict: 409,
            UnknownScreening: 404,
            UnknownChangeRequest: 404,
            UnknownChangeTarget: 404,
            ChangeParameterConflict: 409,
            ChangeBusy: 409,
            ChangeBindingConflict: 409,
            StaleChangeRevision: 409,
            DeliveryNotLoaded: 409,
            NewRevisionTooLong: 422,
        }

        def route(self, method, path, query, data):
            endpoint = method, path
            with closing(open_control_db(database)) as db:
                if endpoint == ('POST', '/scripts'):
                    return 200, register_script(db, data).as_dict()
                if endpoint == ('POST', '/screenings'):
                    return 200, freeze_screening(db, data).as_dict()
                if endpoint == ('GET', '/screenings'):
                    screening_id, = query_fields(query, 'screening')
                    screening = find_screening(db, screening_id)
                    if screening is None:
                        raise UnknownScreening('unknown screening')
                    return 200, screening.as_dict()
                if endpoint == ('POST', '/dispatch'):
                    screening, hall = read_fields(data, 'screening', 'hall')
                    record = dispatch_to_hall(db, screening, hall, hall_urls, timeout=timeout)
                    return (202 if record.receipt is None else 200), record.as_dict()
                if endpoint == ('GET', '/dispatch'):
                    screening, hall = query_fields(query, 'screening', 'hall')
                    record = find_delivery(db, screening, hall)
                    if record is None:
                        raise HTTPProblem(404, 'no prepared delivery for this screening and hall')
                    return 200, record.as_dict()
                if endpoint == ('POST', '/receipts'):
                    return 200, submit_receipt(db, data).as_dict()
                if endpoint == ('POST', '/cue-changes'):
                    change = submit_change(db, data, hall_urls, timeout=timeout)
                    status = 200 if change.state in ('applied', 'rejected') else 202
                    return status, change.as_dict()
                if endpoint == ('GET', '/cue-changes'):
                    request_id, = query_fields(query, 'request_id')
                    return 200, read_change(db, request_id).as_dict()
                if endpoint == ('GET', '/reports'):
                    screening, = query_fields(query, 'screening')
                    return 200, read_screening_report(db, screening)
                raise HTTPProblem(404, 'unknown control interface')

    return ControlHandler


def run_control(database, port, hall_urls, *, timeout=3):
    serve_loopback(port, make_control_handler(database, hall_urls, timeout=timeout))


def main(argv=None):
    parser = argparse.ArgumentParser(description='双厅放映控制端')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    init.add_argument('--db', required=True)
    init.add_argument('--samples', default='examples/festival.json')
    serve = commands.add_parser('serve')
    serve.add_argument('--db', required=True)
    serve.add_argument('--port', type=int, required=True)
    serve.add_argument('--hall-a', required=True)
    serve.add_argument('--hall-b', required=True)
    serve.add_argument('--timeout', type=float, default=3)
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            samples = json.loads(Path(args.samples).read_text(encoding='utf-8'))
            initialize_control_schema(args.db)
            with closing(open_control_db(args.db)) as db:
                initialize_sample_revisions(db, samples)
        else:
            run_control(args.db, args.port, {'A': args.hall_a, 'B': args.hall_b}, timeout=args.timeout)
    except (OSError, OverflowError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f'{error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
