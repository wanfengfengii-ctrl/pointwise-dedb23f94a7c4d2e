"""Live demonstration of the two-hall cue-change workflow.

Boots the real controller and both hall agents over loopback HTTP, then drives
them with actual requests: a shared switch, a first-start rejection, a paused
cue whose change must stay pending until the hall is back, and first-start
receipt reconciliation.
"""
import json
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.support import Festival


def show(title, value):
    print(f'{title} {json.dumps(value, ensure_ascii=False, sort_keys=True)}', flush=True)


def change(festival, body, *, allowed=(200, 202)):
    status, response = festival.call('control', 'POST', '/cue-changes', body)
    assert status in allowed, (status, response)
    return status, response


def body(request_id, screening, cue='arrival', expected='v1', new='preview'):
    return {'request_id': request_id, 'screening': screening, 'cue': cue,
            'expected_revision': expected, 'new_revision': new}


def prepare(festival, screening, *, slots, halls=('A', 'B')):
    festival.call('control', 'POST', '/scripts', {
        'program': 'harbor', 'cue': 'arrival', 'revision': 'v1',
        'sample': 'ferry-arriving', 'duration_ms': 300,
    })
    festival.call('control', 'POST', '/scripts', {
        'program': 'harbor', 'cue': 'exit', 'revision': 'v1',
        'sample': 'exit-door', 'duration_ms': 180,
    })
    festival.call('control', 'POST', '/screenings', {
        'screening': screening, 'program': 'harbor',
        'halls': {'A': 1000, 'B': 3000}, 'slots': slots,
    })
    for hall in halls:
        festival.call('control', 'POST', '/dispatch', {'screening': screening, 'hall': hall})


def rows(festival, screening):
    return [[row['hall'], row['cue'], row['planned_revision'], row['actual_revision'], row['state']]
            for row in festival.call('control', 'GET', '/reports',
                                     query={'screening': screening})[1]['rows']]


def shared_switch(festival, screening):
    prepare(festival, screening, slots=[
        {'cue': 'arrival', 'revision': 'v1', 'start_ms': 400, 'end_ms': 700},
    ])
    status, applied = change(festival, body('S1', screening))
    show('SWITCH_VERDICT', {'status': status, **applied})

    festival.clocks['A'].set(1440)
    festival.clocks['B'].set(3440)
    firsts = {hall: festival.call(hall, 'POST', '/start',
                                  {'screening': screening, 'cue': 'arrival'})[1]
              for hall in ('A', 'B')}
    show('SWITCH_FIRST_STARTS', {hall: [first['revision'], first['started_ms']]
                                 for hall, first in firsts.items()})
    for receipt in firsts.values():
        festival.call('control', 'POST', '/receipts', receipt)
    show('SWITCH_REPORT', rows(festival, screening))


def first_start_rejection(festival, screening):
    prepare(festival, screening, slots=[
        {'cue': 'arrival', 'revision': 'v1', 'start_ms': 400, 'end_ms': 700},
    ])
    # Hall A really starts v1; only its reply is lost, so the centre is blind.
    festival.wire.drop_reply('A', 'POST', '/start')
    festival.clocks['A'].set(1400)
    try:
        festival.call('A', 'POST', '/start', {'screening': screening, 'cue': 'arrival'})
    except RemoteDisconnected:
        pass
    first_a = festival.wire.last('response', 'A', 'POST', '/start')[1]
    blind = festival.call('control', 'GET', '/reports',
                          query={'screening': screening})[1]['rows'][0]
    show('REJECT_BLIND_REPORT', {'state': blind['state'], 'actual_revision': blind['actual_revision']})

    status, rejected = change(festival, body('R1', screening))
    show('REJECT_VERDICT', {'status': status, **rejected})
    festival.clocks['B'].set(3400)
    first_b = festival.call('B', 'POST', '/start',
                            {'screening': screening, 'cue': 'arrival'})[1]
    show('REJECT_SECOND_HALL', [first_b['revision'], first_b['started_ms']])
    festival.call('control', 'POST', '/receipts', first_a)
    festival.call('control', 'POST', '/receipts', first_b)
    show('REJECT_REPORT', rows(festival, screening))


def paused_then_resume(festival, screening):
    prepare(festival, screening, slots=[
        {'cue': 'arrival', 'revision': 'v1', 'start_ms': 400, 'end_ms': 700},
        {'cue': 'exit', 'revision': 'v1', 'start_ms': 100, 'end_ms': 280},
    ])
    # B pauses the target but the acknowledgement is lost on the way back.
    festival.wire.drop_reply('B', 'POST', '/cue-change/prepare')
    status, pending = change(festival, body('P1', screening))
    show('PAUSE_PENDING', {'status': status, **pending})
    festival.clocks['A'].set(1440)
    festival.clocks['B'].set(3100)
    show('PAUSE_OTHER_CUE', festival.call('B', 'POST', '/start',
                                          {'screening': screening, 'cue': 'exit'})[1]['revision'])
    festival.clocks['B'].set(3400)
    show('PAUSE_TARGET_BLOCKED', festival.call('B', 'POST', '/start',
                                               {'screening': screening, 'cue': 'arrival'}))
    # Rebuild the hall that kept the pause, then resume with the same number.
    festival.restart('B')
    status, applied = change(festival, body('P1', screening))
    show('PAUSE_RESUMED', {'status': status, **applied})
    firsts = {hall: festival.call(hall, 'POST', '/start',
                                  {'screening': screening, 'cue': 'arrival'})[1]
              for hall in ('A', 'B')}
    show('PAUSE_FIRST_STARTS', {hall: [first['revision'], first['started_ms']]
                                for hall, first in firsts.items()})
    for receipt in firsts.values():
        festival.call('control', 'POST', '/receipts', receipt)
    show('PAUSE_REPORT', rows(festival, screening))


def main():
    with TemporaryDirectory() as directory:
        festival = Festival(directory)
        try:
            for service in ('A', 'B', 'control'):
                festival.start(service)
            assert festival.initialize() == 0
            shared_switch(festival, 'demo-switch')
            first_start_rejection(festival, 'demo-reject')
            paused_then_resume(festival, 'demo-pause')
        finally:
            festival.close()
    print('DEMO OK', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
