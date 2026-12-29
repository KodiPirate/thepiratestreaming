"""One session per provider per search. Never share account or index cookies."""

import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from html import unescape
from urllib.parse import urlsplit

import requests
import xbmc

from .dom_parser import parseDOM as parseDOM

_current = ContextVar("provider_search", default=None)
MAX_RESPONSE = 4 * 1024 * 1024


class Search:
    def __init__(self, deadline, cancelled, filters):
        self.deadline = deadline
        self.cancelled = cancelled
        self.filters = filters
        self.http = None
        self.errors = 0
        self.values = {}
        self.last = None

    def stopped(self):
        return self.cancelled() or time.monotonic() >= self.deadline

    def fetch(self, url, timeout, post, headers, limit, output):
        if self.stopped():
            raise TimeoutError("Search stopped")
        target = urlsplit(url)
        if target.scheme != 'https' or not target.hostname or target.username is not None:
            raise ValueError("Expected an HTTPS provider")
        # Single episode and pack parsers can request the same document.
        # Retain only the last small, identical GET, never a provider login.
        key = (url, limit) if post is None and not headers and not output else None
        if key and self.last and key == self.last[0]:
            return self.last[1]
        self.last = None
        if self.http is None:
            self.http = requests.Session()
            self.http.trust_env = False
            self.http.headers.update({'User-Agent': 'ThePirateScrapers/1.0', 'Accept-Language': 'en-US'})
        remaining = min(float(timeout), self.deadline - time.monotonic())
        if remaining <= 0:
            raise TimeoutError("Search stopped")
        with self.http.request('POST' if post is not None else 'GET', url, data=post,
                               headers=headers, stream=True, allow_redirects=False,
                               timeout=(min(3, remaining), min(4, remaining))) as response:
            if response.status_code not in (200, 201):
                raise OSError("Provider returned HTTP %d" % response.status_code)
            body = bytearray()
            cap = int(limit) * 1024 if limit else None
            for chunk in response.iter_content(min(16384, cap) if cap else 16384):
                if self.stopped():
                    raise TimeoutError("Search stopped")
                if cap:
                    chunk = chunk[:cap - len(body)]
                if len(body) + len(chunk) > MAX_RESPONSE:
                    raise ValueError("Provider response too large")
                body.extend(chunk)
                if cap and len(body) >= cap:
                    break
            text = body.decode(response.encoding or 'utf-8', errors='replace')
            if output == 'extended':
                cookies = '; '.join('%s=%s' % (c.name, c.value) for c in response.cookies)
                return text, str(response.status_code), response.headers, dict(headers or {}), cookies
            if key and len(body) <= 512 * 1024:
                self.last = key, text
            return text


@contextmanager
def search_session(deadline, cancelled, filters):
    search = Search(deadline, cancelled, filters)
    token = _current.set(search)
    try:
        yield search
    finally:
        _current.reset(token)
        if search.http is not None:
            search.http.close()


def stopped():
    search = _current.get()
    return search.stopped() if search else False


def current_filters():
    search = _current.get()
    return search.filters if search else None


def request(url, timeout=5, post=None, headers=None, limit=None, output=''):
    search = _current.get()
    if search is None:
        # Other consumers of the single-provider API need no session setup.
        with search_session(time.monotonic() + float(timeout), lambda: False, None) as search:
            return search.fetch(url, timeout, post, headers, limit, output)
    try:
        return search.fetch(url, timeout, post, headers, limit, output)
    except (requests.RequestException, ValueError, OSError, LookupError):
        search.errors += 1
        raise


def once(function, *args):
    """Share discovery and short-lived provider tokens only within this search."""
    search = _current.get()
    if search is None:
        return function(*args)
    key = function.__name__, args
    if key not in search.values:
        search.values[key] = function(*args)
    result = search.values[key]
    return result.copy() if isinstance(result, dict) else result


def scraper_error(provider):
    search = _current.get()
    if search:
        search.errors += 1
        if search.errors > 2 or search.stopped():
            return
    xbmc.log('ThePirateScrapers: %s request or parsing error' % provider, xbmc.LOGDEBUG)


def replaceHTMLCodes(text):
    text = re.sub(r'(&#[0-9]+)([^;0-9]+)', r'\1;\2', text or '')
    return unescape(unescape(text)).strip()
