import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class HallUnavailable(Exception):
    pass


class HallChangeConflict(Exception):
    pass


class HallChangeUnknown(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def call_hall(base_url, action, payload, *, timeout=3):
    request = Request(
        f'{base_url.rstrip("/")}/cue-change/{action}',
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            answer = json.load(response)
    except HTTPError as error:
        error.close()
        if error.code == 404:
            raise HallChangeUnknown('the hall does not know this cue change') from error
        if error.code >= 500:
            raise HallUnavailable('the hall failed the cue change') from error
        raise HallChangeConflict('the hall rejected the cue change') from error
    except (OSError, URLError, HTTPException, ValueError) as error:
        raise HallUnavailable('no valid cue change response received') from error
    if status != 200 or not isinstance(answer, dict):
        raise HallUnavailable('no valid cue change response received')
    return answer
