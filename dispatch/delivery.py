import json
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from dispatch.envelopes import decode_load_receipt, encode_envelope
from dispatch.prepare import prepare_delivery
from dispatch.receipts import LoadReceiptConflict, confirm_delivery, find_delivery


class LoadUnconfirmed(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def post_load(base_url, envelope, *, timeout=3):
    request = Request(
        f'{base_url.rstrip("/")}/load',
        data=json.dumps(encode_envelope(envelope)).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.status != 200:
                raise LoadUnconfirmed('hall did not confirm loading')
            return decode_load_receipt(json.load(response))
    except (OSError, URLError, HTTPException, ValueError) as error:
        if isinstance(error, URLError) and hasattr(error, 'close'):
            error.close()
        raise LoadUnconfirmed('no valid load response received') from error


def dispatch_to_hall(db, screening, hall, hall_urls, *, timeout=3):
    prepared = prepare_delivery(db, screening, hall)
    if prepared.receipt is not None:
        return prepared

    try:
        receipt = post_load(hall_urls[hall], prepared.envelope, timeout=timeout)
        return confirm_delivery(db, prepared.envelope, receipt)
    except (LoadUnconfirmed, LoadReceiptConflict):
        # A simultaneous retry may have recorded a valid confirmation.
        return find_delivery(db, screening, hall)
