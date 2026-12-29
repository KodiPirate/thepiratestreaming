"""Transport for read-only, first-party availability checks."""
import requests


def request_status(url, token, *, data=None, params=None, json=None):
    if not token or token == 'empty_setting':
        return None
    method = 'POST' if data is not None or json is not None else 'GET'
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({'User-Agent': 'The Pirate for Kodi', 'Authorization': 'Bearer ' + token})
        with session.request(method, url, data=data, params=params, json=json,
                             timeout=(3, 4), allow_redirects=False) as response:
            if response.status_code == 200:
                return response.json()
    return None
